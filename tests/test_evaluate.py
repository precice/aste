#!/usr/bin/env python3
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy

TOOL = Path(__file__).resolve().parents[1] / "src" / "precice-aste-evaluate"


class EvaluateDifferenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_mesh(self, suffix=".vtk"):
        path = self.root / ("input" + suffix)
        mesh = vtk.vtkUnstructuredGrid()
        points = vtk.vtkPoints()
        for i in range(3):
            points.InsertNextPoint(float(i), 0.0, 0.0)
        mesh.SetPoints(points)
        arrays = {
            "Values": np.array([1, 3, 8], dtype=np.int32),
            "Reference": np.array([2, 3, 5], dtype=np.int32),
            "Vector": np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]),
            "VectorReference": np.array(
                [[1.0, 1.0, 1.0], [1.0, 2.0, 3.0], [3.0, 3.0, 3.0]]
            ),
        }
        for name, values in arrays.items():
            array = numpy_to_vtk(values, deep=True)
            array.SetName(name)
            mesh.GetPointData().AddArray(array)
        strings = vtk.vtkStringArray()
        strings.SetName("Labels")
        for _ in range(3):
            strings.InsertNextValue("label")
        mesh.GetPointData().AddArray(strings)
        writer = (
            vtk.vtkUnstructuredGridWriter()
            if suffix == ".vtk"
            else vtk.vtkXMLUnstructuredGridWriter()
        )
        writer.SetFileName(str(path))
        writer.SetInputData(mesh)
        self.assertEqual(writer.Write(), 1)
        return path

    def run_tool(self, mesh, *args):
        return subprocess.run(
            [
                sys.executable,
                str(TOOL),
                "--mesh",
                str(mesh),
                "--data",
                "Difference",
                "--output",
                "output" + mesh.suffix,
                "--directory",
                str(self.root),
                *args,
            ],
            cwd=self.root,
            text=True,
            capture_output=True,
        )

    def read_result(self, suffix=".vtk"):
        reader = (
            vtk.vtkUnstructuredGridReader()
            if suffix == ".vtk"
            else vtk.vtkXMLUnstructuredGridReader()
        )
        if suffix == ".vtk":
            reader.ReadAllScalarsOn()
            reader.ReadAllVectorsOn()
        reader.SetFileName(str(self.root / ("output" + suffix)))
        reader.Update()
        array = reader.GetOutput().GetPointData().GetArray("Difference")
        self.assertIsNotNone(array)
        return vtk_to_numpy(array).copy()

    def test_reference_fields(self):
        cases = [
            (".vtk", "Values", "Reference", [-1, 0, 3]),
            (".vtu", "Values", "Reference", [-1, 0, 3]),
            (
                ".vtk",
                "Vector",
                "VectorReference",
                [[0, 1, 2], [3, 3, 3], [4, 5, 6]],
            ),
        ]
        for suffix, values, reference, expected in cases:
            with self.subTest(suffix=suffix, values=values):
                mesh = self.write_mesh(suffix)
                result = self.run_tool(
                    mesh,
                    "--diff",
                    "--diffdata",
                    values,
                    "--refdata",
                    reference,
                    "--stats",
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                np.testing.assert_allclose(self.read_result(suffix), expected)
                stats = json.loads((self.root / "output.stats.json").read_text())
                self.assertEqual(stats["count"], 3)
                self.assertEqual(stats["abs_max"], np.max(np.abs(expected)))

    def test_function_difference(self):
        mesh = self.write_mesh()
        result = self.run_tool(
            mesh, "--diff", "--diffdata", "Values", "--function", "2*x"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        np.testing.assert_allclose(self.read_result(), [1, 1, 4])

    def test_function_evaluation(self):
        mesh = self.write_mesh()
        result = self.run_tool(mesh, "--function", "x+1")
        self.assertEqual(result.returncode, 0, result.stderr)
        np.testing.assert_allclose(self.read_result(), [1, 2, 3])

    def test_invalid_reference_fields(self):
        cases = [
            (("--diff", "--diffdata", "Values", "--refdata", "Missing"), "no data"),
            (
                ("--diff", "--diffdata", "Vector", "--refdata", "Reference"),
                "different shapes",
            ),
            (
                ("--diff", "--diffdata", "Values", "--refdata", "Labels"),
                "numeric values",
            ),
            (("--refdata", "Reference"), "--refdata requires --diff"),
            (
                (
                    "--diff",
                    "--diffdata",
                    "Values",
                    "--refdata",
                    "Reference",
                    "--function",
                    "x",
                ),
                "not allowed with argument",
            ),
        ]
        mesh = self.write_mesh()
        for args, message in cases:
            with self.subTest(args=args):
                result = self.run_tool(mesh, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.root / "output.vtk").exists())


if __name__ == "__main__":
    unittest.main()
