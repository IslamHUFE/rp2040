
import json
import base64
import struct
from pathlib import Path

import numpy as np


# ============================================================
# 1. Locate project and baseline directories
# ============================================================

ROOT = Path(__file__).resolve().parent

if (ROOT / "air_field.npz").exists():
    CASE = ROOT
    PROJECT_ROOT = ROOT.parent

elif (ROOT / "baseline" / "air_field.npz").exists():
    CASE = ROOT / "baseline"
    PROJECT_ROOT = ROOT

else:
    raise FileNotFoundError(
        "Cannot find air_field.npz. "
        "Place this script inside thermal_sim or baseline."
    )

print("Project:", PROJECT_ROOT)
print("Case:", CASE)


# ============================================================
# 2. Read temperature and metadata
# ============================================================

air_file = CASE / "air_field.npz"

with np.load(air_file, allow_pickle=True) as data:
    T_C = np.asarray(data["T"], dtype=np.float32)
    meta_raw = data["meta"]

    if meta_raw.ndim == 0:
        meta_raw = meta_raw.item()

    if isinstance(meta_raw, bytes):
        meta_raw = meta_raw.decode("utf-8")

    if isinstance(meta_raw, str):
        meta = json.loads(meta_raw)
    else:
        meta = dict(meta_raw)

print("\nMetadata:")
print(json.dumps(meta, indent=2, default=str))


# ============================================================
# 3. Locate matching air mesh and flow
# ============================================================

key = meta["key"]

mesh_path = PROJECT_ROOT / "air" / key / "mesh.npz"

flow_value = Path(meta["flow_dir"])

if flow_value.is_absolute():
    flow_dir = flow_value
else:
    flow_dir = PROJECT_ROOT / flow_value

print("\nAir mesh:", mesh_path)
print("Flow directory:", flow_dir)

if not mesh_path.exists():
    raise FileNotFoundError(f"Mesh not found: {mesh_path}")

if not flow_dir.exists():
    raise FileNotFoundError(f"Flow directory not found: {flow_dir}")


# ============================================================
# 4. Read mesh
# ============================================================

with np.load(mesh_path, allow_pickle=True) as data:
    print("\nMesh arrays:", data.files)

    X = np.asarray(data["X"], dtype=np.float64)
    tet = np.asarray(data["bulk"], dtype=np.int64)


# ============================================================
# 5. Read velocity and turbulent viscosity
# ============================================================

velocity_path = flow_dir / "velocity.npy"

if not velocity_path.exists():
    raise FileNotFoundError(
        f"Velocity file not found: {velocity_path}"
    )

U = np.asarray(
    np.load(velocity_path),
    dtype=np.float32
)

nut_path = flow_dir / "nut.npy"

nut = None

if nut_path.exists():
    nut = np.asarray(
        np.load(nut_path),
        dtype=np.float32
    )


# ============================================================
# 6. Validate data
# ============================================================

n = len(X)

print("\nValidating data...")

assert X.ndim == 2 and X.shape[1] == 3, \
    f"Invalid coordinates shape: {X.shape}"

assert tet.ndim == 2 and tet.shape[1] == 4, \
    f"Invalid tetrahedral connectivity: {tet.shape}"

assert len(T_C) == n, \
    f"Temperature count mismatch: {len(T_C)} != {n}"

assert U.shape == (n, 3), \
    f"Velocity shape mismatch: {U.shape} != {(n, 3)}"

assert tet.size > 0, "Mesh contains no tetrahedra"

assert tet.min() >= 0 and tet.max() < n, \
    "Invalid mesh connectivity indices"

if nut is not None:
    assert len(nut) == n, \
        f"Nut count mismatch: {len(nut)} != {n}"

assert np.isfinite(X).all(), "Invalid coordinate values"
assert np.isfinite(T_C).all(), "Invalid temperature values"
assert np.isfinite(U).all(), "Invalid velocity values"

print("Nodes:", n)
print("Tetrahedra:", len(tet))
print("Temperature:", T_C.min(), "to", T_C.max(), "°C")
print("Velocity max:", np.linalg.norm(U, axis=1).max(), "m/s")


# ============================================================
# 7. Prepare VTK arrays
# ============================================================

T_K = (T_C + 273.15).astype("<f4")

speed = np.linalg.norm(U, axis=1).astype("<f4")

connectivity = tet.reshape(-1).astype("<i8")

offsets = (
    4 * np.arange(1, len(tet) + 1)
).astype("<i8")

types = np.full(
    len(tet),
    10,
    dtype=np.uint8
)


# ============================================================
# 8. VTK XML binary array writer
# ============================================================

def vtk_array(name, array, vtk_type, components=1):

    a = np.ascontiguousarray(array)

    raw = a.tobytes()

    block = struct.pack("<Q", len(raw)) + raw

    encoded = base64.b64encode(block).decode("ascii")

    nc = (
        f' NumberOfComponents="{components}"'
        if components > 1
        else ""
    )

    return (
        f'<DataArray type="{vtk_type}" Name="{name}"'
        f'{nc} format="binary">{encoded}</DataArray>\n'
    )


# ============================================================
# 9. Export VTU
# ============================================================

output = CASE / "air_flow.vtu"

print("\nExporting:", output)

with open(output, "w", encoding="utf-8") as f:

    f.write(
        '<?xml version="1.0"?>\n'
        '<VTKFile type="UnstructuredGrid" version="1.0" '
        'byte_order="LittleEndian" header_type="UInt64">\n'
        '<UnstructuredGrid>\n'
        f'<Piece NumberOfPoints="{n}" '
        f'NumberOfCells="{len(tet)}">\n'
    )

    # Point data
    f.write(
        '<PointData Scalars="Temperature_C" '
        'Vectors="Velocity_m_s">\n'
    )

    f.write(
        vtk_array(
            "Temperature_C",
            T_C.astype("<f4"),
            "Float32"
        )
    )

    f.write(
        vtk_array(
            "Temperature_K",
            T_K,
            "Float32"
        )
    )

    f.write(
        vtk_array(
            "Velocity_m_s",
            U.astype("<f4"),
            "Float32",
            3
        )
    )

    f.write(
        vtk_array(
            "Speed_m_s",
            speed,
            "Float32"
        )
    )

    if nut is not None:
        f.write(
            vtk_array(
                "TurbulentViscosity",
                nut.astype("<f4"),
                "Float32"
            )
        )

    f.write('</PointData>\n')

    # Points
    f.write('<Points>\n')

    f.write(
        vtk_array(
            "Points",
            X.astype("<f8"),
            "Float64",
            3
        )
    )

    f.write('</Points>\n')

    # Cells
    f.write('<Cells>\n')

    f.write(
        vtk_array(
            "connectivity",
            connectivity,
            "Int64"
        )
    )

    f.write(
        vtk_array(
            "offsets",
            offsets,
            "Int64"
        )
    )

    f.write(
        vtk_array(
            "types",
            types,
            "UInt8"
        )
    )

    f.write('</Cells>\n')

    f.write('</Piece>\n')
    f.write('</UnstructuredGrid>\n')
    f.write('</VTKFile>\n')


# ============================================================
# 10. Verify output
# ============================================================

if not output.exists():
    raise RuntimeError("Export failed: output file was not created")

if output.stat().st_size == 0:
    raise RuntimeError("Export failed: output file is empty")

print("\n====================================")
print("EXPORT COMPLETED SUCCESSFULLY")
print("====================================")
print("Output:", output)
print("File size:", round(output.stat().st_size / (1024**2), 2), "MB")
print("Points:", n)
print("Cells:", len(tet))
print("====================================")
