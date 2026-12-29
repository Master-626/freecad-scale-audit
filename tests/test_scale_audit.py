import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scale_audit import audit, InvalidInput, MAX_BYTES, METHOD
from freecad_measure import save_pair

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
RUNS = ["native-run-1", "native-run-2"]
EXPECTED = {
    "torus_negative_2p5x": 1,
    "torus_negative_1p5x": 1,
    "torus_negative_uniform": 0,
    "torus_positive_2p5x": 0,
    "torus_positive_1p5x": 0,
    "box_2p5x": 0,
    "box_anisotropic": 0,
}


def solid(extents, volume):
    return {"extents_mm": list(extents), "volume_mm3": volume, "valid": True, "solid_count": 1}


def example():
    return {"schema_version": 1, "measurement_method": METHOD,
            "requested_scale": [2.5, 0.5, 1.5],
            "before": solid((10,20,30),6000),
            "after": solid((25,10,45),11250)}


def invoke(path, *args):
    return subprocess.run([sys.executable,"-B",str(ROOT/"scale_audit.py"),str(path),*args],
                          capture_output=True,timeout=15)


class ScaleAuditTests(unittest.TestCase):
    def test_positive_exact(self):
        r = audit(example())
        self.assertEqual(r["exit_code"],0)
        self.assertFalse(r["axis_mismatches"])
        self.assertEqual(r["volume_mm3"]["expected"],11250)

    def test_isotropic_wrong_with_correct_volume(self):
        d = example()
        scale = math.prod(d["requested_scale"])**(1/3)
        d["after"]["extents_mm"] = [s*scale for s in d["before"]["extents_mm"]]
        r = audit(d)
        self.assertEqual(r["exit_code"],1)
        self.assertEqual(r["axis_mismatches"],["x","y","z"])
        self.assertTrue(r["volume_agrees_but_axes_do_not"])

    def test_single_axis_mismatch(self):
        d = example(); d["after"]["extents_mm"][1]=11
        r=audit(d)
        self.assertEqual(r["axis_mismatches"],["y"])
        self.assertTrue(r["volume_mm3"]["matches"])

    def test_volume_only_mismatch(self):
        d=example(); d["after"]["volume_mm3"]=11250*1.02
        r=audit(d)
        self.assertEqual(r["exit_code"],1)
        self.assertEqual(r["axis_mismatches"],[])
        self.assertFalse(r["volume_mm3"]["matches"])

    def test_uniform_control(self):
        d=example(); d["requested_scale"]=[2,2,2]; d["after"]=solid([20,40,60],48000)
        self.assertEqual(audit(d)["exit_code"],0)

    def test_axis_absolute_tolerance(self):
        d=example(); d["after"]["extents_mm"][0]+=0.00005
        self.assertEqual(audit(d,axis_rel=0)["exit_code"],0)
        self.assertEqual(audit(d,axis_rel=0,axis_abs_mm=0.00001)["exit_code"],1)

    def test_axis_relative_tolerance(self):
        d=example(); d["after"]["extents_mm"][0]=25.001
        self.assertEqual(audit(d,axis_rel=0.0001,axis_abs_mm=0)["exit_code"],0)
        self.assertEqual(audit(d,axis_rel=0.00001,axis_abs_mm=0)["exit_code"],1)

    def test_relative_tolerance_uses_expected_not_observed(self):
        d=example(); d["after"]["extents_mm"][0]=25.252
        # 1.008% of expected, but under 1% of observed. Must fail.
        self.assertEqual(audit(d,axis_rel=.01,axis_abs_mm=0)["exit_code"],1)

    def test_volume_tolerance_explicit(self):
        d=example(); d["after"]["volume_mm3"]*=1.003255
        self.assertEqual(audit(d)["exit_code"],0)
        self.assertEqual(audit(d,volume_rel=0.001)["exit_code"],1)

    def test_bad_tolerances(self):
        for key in ("axis_rel","axis_abs_mm","volume_rel"):
            for value in (-1,float("nan"),float("inf"),True,"0.1"):
                with self.subTest(key=key,value=value), self.assertRaises(InvalidInput):
                    audit(example(),**{key:value})

    def test_relative_tolerance_max(self):
        for key in ("axis_rel","volume_rel"):
            with self.assertRaises(InvalidInput): audit(example(),**{key:1.01})

    def test_bad_scale(self):
        for scales in ([0,1,1],[-1,1,1],[1,1],[1,1,1,1],[True,1,1],
                       [float("inf"),1,1],["2.5",1,1],["rotate","y","z"],None):
            d=example(); d["requested_scale"]=scales
            with self.subTest(scale=scales),self.assertRaises(InvalidInput): audit(d)

    def test_bad_schema(self):
        for field,value in (("schema_version",True),("schema_version",2),("measurement_method","rough_bbox")):
            d=example(); d[field]=value
            with self.assertRaises(InvalidInput): audit(d)

    def test_missing_and_unknown_fields(self):
        d=example(); del d["after"]
        with self.assertRaises(InvalidInput): audit(d)
        d=example(); d["private_path"]="secret"
        with self.assertRaises(InvalidInput): audit(d)

    def test_invalid_shape(self):
        for side in ("before","after"):
            for field,value in (("valid",False),("valid",1),("solid_count",0),
                                ("solid_count",2),("solid_count",True),("volume_mm3",0),
                                ("volume_mm3",-1),("extents_mm",[0,10,10]),("extents_mm",[1,2])):
                d=example(); d[side][field]=value
                with self.subTest(side=side,field=field,value=value),self.assertRaises(InvalidInput): audit(d)

    def test_overflow_and_underflow(self):
        for factors in ([1e308,1e308,1],[1e-300,1e-300,1e-300]):
            d=example(); d["requested_scale"]=factors
            with self.assertRaises(InvalidInput): audit(d)

    def test_does_not_mutate_measurements(self):
        d=example(); prior=copy.deepcopy(d); audit(d)
        self.assertEqual(d,prior)


class CliTests(unittest.TestCase):
    def test_cli_sha_and_non_mutation(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"private_模型.json"; raw=json.dumps(example()).encode("utf-8"); path.write_bytes(raw)
            cp=invoke(path)
            self.assertEqual((cp.returncode,cp.stderr),(0,b""))
            d=json.loads(cp.stdout)
            self.assertEqual(d["input_sha256"],hashlib.sha256(raw).hexdigest())
            self.assertEqual(path.read_bytes(),raw)
            self.assertNotIn("private_",cp.stdout.decode())

    def test_cli_bad_json(self):
        for raw in (b"not-json",b'{"schema_version":1,"schema_version":1}',b'{"x":NaN}',
                    b'{"x":Infinity}',b'\xff',b"["*2000+b"]"*2000):
            with tempfile.TemporaryDirectory() as temp:
                path=Path(temp)/"private-canary.json"; path.write_bytes(raw)
                cp=invoke(path)
                self.assertEqual((cp.returncode,cp.stderr),(2,b""))
                self.assertEqual(json.loads(cp.stdout)["status"],"inconclusive")
                self.assertNotIn(b"private-canary",cp.stdout)

    def test_cli_oversized_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"over.json"; p.write_bytes(b" "*(MAX_BYTES+1))
            cp=invoke(p)
            self.assertEqual(cp.returncode,2)
            self.assertEqual(json.loads(cp.stdout)["errors"],["measurement_file_too_large"])

    def test_cli_missing_and_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            for p in (Path(tmp),Path(tmp)/"private-missing.json"):
                cp=invoke(p)
                self.assertEqual((cp.returncode,cp.stderr),(2,b""))
                self.assertNotIn(b"private-missing",cp.stdout)

    def test_cli_invalid_numeric(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"a.json"; p.write_text(json.dumps(example()),encoding="utf-8")
            for args in (("--axis-rel","nan"),("--axis-abs-mm","-1"),("--volume-rel","inf")):
                cp=invoke(p,*args)
                self.assertEqual(cp.returncode,2)
                self.assertEqual(json.loads(cp.stdout)["status"],"inconclusive")

    def test_cli_exit_one(self):
        d=example(); d["after"]["extents_mm"]=[10,10,45]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"a.json"; p.write_text(json.dumps(d),encoding="utf-8")
            cp=invoke(p); self.assertEqual(cp.returncode,1)
            self.assertTrue(json.loads(cp.stdout)["volume_agrees_but_axes_do_not"])


class NativeEvidenceTests(unittest.TestCase):
    def test_manifest_exact(self):
        paths = {p.relative_to(EVIDENCE).as_posix() for run in EVIDENCE.glob("native-run-*")
                 for p in run.rglob("*") if p.is_file() or p.is_symlink()}
        names = {"native-index.json"}
        for name in EXPECTED:
            names.update(name + suffix for suffix in (".json", "-report.json", "-source.brep", "-result.brep"))
        self.assertEqual(paths, {f"{run}/{name}" for run in RUNS for name in names})
        entries={}
        for line in (EVIDENCE/"SHA256SUMS").read_text("ascii").splitlines():
            digest,name=line.split("  ",1)
            self.assertRegex(digest,r"^[0-9a-f]{64}$")
            self.assertNotIn(name,entries)
            entries[name]=digest
        self.assertEqual(set(entries),paths)
        self.assertEqual(len(entries),58)
        for name,digest in entries.items():
            self.assertEqual(hashlib.sha256((EVIDENCE/name).read_bytes()).hexdigest(),digest,name)

    def test_replay_14_cli_reports(self):
        for run in RUNS:
            for name,code in EXPECTED.items():
                with self.subTest(run=run,name=name):
                    source=EVIDENCE/run/(name+".json")
                    expected=(EVIDENCE/run/(name+"-report.json")).read_bytes()
                    cp=invoke(source)
                    self.assertEqual((cp.returncode,cp.stderr),(code,b""))
                    # Float serialization follows Python's deterministic JSON
                    # encoder; normalize only Windows stdout newlines.
                    self.assertEqual(cp.stdout.replace(b"\r\n",b"\n"),expected)

    def test_native_controls_match_analytic_expectations(self):
        for run in RUNS:
            for name,code in EXPECTED.items():
                d=json.loads((EVIDENCE/run/(name+".json")).read_bytes())
                self.assertTrue(d["before"]["valid"] and d["after"]["valid"])
                self.assertEqual(d["before"]["solid_count"],1)
                self.assertEqual(d["after"]["solid_count"],1)
                r=audit(d)
                if name.startswith("torus_negative_") and code==1:
                    cube=math.prod(d["requested_scale"])**(1/3)
                    self.assertTrue(r["volume_agrees_but_axes_do_not"])
                    self.assertEqual(r["axis_mismatches"],["x","y","z"])
                    for a,b in zip(d["before"]["extents_mm"],d["after"]["extents_mm"]):
                        self.assertAlmostEqual(b/a,cube,places=6)
                # Independent analytic source: 2*pi^2*R*r^2 or box LWH.
                theoretical=500*math.pi**2 if name.startswith("torus") else 6000.
                self.assertAlmostEqual(d["before"]["volume_mm3"]/theoretical,1.,places=6)

    def test_same_native_index_and_measurements(self):
        a,b=[json.loads((EVIDENCE/run/"native-index.json").read_bytes()) for run in RUNS]
        self.assertEqual(a,b)
        self.assertEqual(a["freecad_version"],["1","0","0"])
        self.assertEqual(a["occt_version"],"7.8.1")
        self.assertCountEqual([row["sample"] for row in a["cases"]], EXPECTED.keys())
        for row in a["cases"]:
            self.assertTrue(row["original_unchanged"])
            self.assertEqual(row["transform_shape"],"returned")
            if row["sample"] in ("torus_negative_2p5x","torus_negative_1p5x"):
                self.assertEqual(row["transform_geometry"],"raised")
                self.assertTrue(row["knots_interval_error"])
        for name in EXPECTED:
            self.assertEqual((EVIDENCE/RUNS[0]/(name+".json")).read_bytes(),(EVIDENCE/RUNS[1]/(name+".json")).read_bytes())


class MeasurementHelperTests(unittest.TestCase):
    class FakeShape:
        def __init__(self, extents, volume, is_null=False):
            self.extents=extents; self.Volume=volume; self.Solids=[object()]
            self.is_null=is_null; self.calls=[]
        def isNull(self): return self.is_null
        def isValid(self): return True
        def optimalBoundingBox(self,*args):
            self.calls.append(args)
            return type("BBox",(),dict(zip(("XLength","YLength","ZLength"),self.extents)))()

    def test_save_new_pair_readonly(self):
        a=self.FakeShape((10,20,30),6000)
        b=self.FakeShape((25,10,45),11250)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"measure.json"
            d=save_pair(a,b,(2.5,.5,1.5),p)
            self.assertEqual(json.loads(p.read_bytes()),d)
            self.assertEqual(audit(d)["exit_code"],0)
            self.assertEqual(a.calls,[(False,False)])
            self.assertEqual(b.calls,[(False,False)])
            raw=p.read_bytes()
            with self.assertRaises(FileExistsError): save_pair(a,b,(1,1,1),p)
            self.assertEqual(raw,p.read_bytes())

    def test_null_shape_refused(self):
        a=self.FakeShape((0,0,0),0,is_null=True)
        b=self.FakeShape((10,20,30),6000)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"measure.json"
            with self.assertRaises(ValueError): save_pair(a,b,(1,1,1),p)
            self.assertFalse(p.exists())
