# OpenFlow Setup and CFD Tutorial

This guide covers a local Ubuntu or Kubuntu setup, preparing an STL in Blender,
and running a three-dimensional CFD case with OpenFlow and OpenFOAM 14.

## 1. Install system prerequisites

Ubuntu 24.04 or newer is recommended because OpenFlow requires Python 3.12 or
newer. Ubuntu 22.04 users must also install a Python 3.12+ interpreter and its
`venv` package. Node.js must be version 20.19+ or 22.12+.

Open a terminal and install basic tools:

```sh
sudo apt update
sudo apt install -y ca-certificates curl wget software-properties-common \
  git python3 python3-venv python3-pip
```

Install a supported Node.js release. The following installs Node.js 22 from
NodeSource:

```sh
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version
npm --version
```

If the default `python3` is older than 3.12, install Python 3.12 or newer and
its virtual-environment package, then run the installer with that interpreter:

```sh
PYTHON=python3.12 ./install.sh
```

## 2. Install OpenFOAM 14 and ParaView

OpenFOAM's Ubuntu repository provides the `openfoam14` package. These commands
follow the [OpenFOAM 14 Ubuntu installation guide](https://openfoam.org/download/14-ubuntu/).

Add the repository signing key and package source:

```sh
sudo sh -c "wget -O - https://dl.openfoam.org/gpg.key > /etc/apt/trusted.gpg.d/openfoam.asc"
sudo add-apt-repository "http://dl.openfoam.org/ubuntu main dev"
```

On Ubuntu 26.04 and newer, check whether `apt update` reports that it is
skipping `binary-amd64v3/Packages`. If it does, force the OpenFOAM source to use
the `amd64` architecture:

```sh
sudo sed -i "s/^\(deb\).*\(http\)/\1 [arch=amd64] \2/" \
  /etc/apt/sources.list.d/*dl_openfoam_org*list
```

Update package metadata and install OpenFOAM 14:

```sh
sudo apt update
sudo apt install -y openfoam14
```

The OpenFOAM package is accompanied by the standard ParaView package. If
`command -v paraview` still returns no path, install it explicitly:

```sh
sudo apt install -y paraview
```

Configure the environment in `~/.bashrc`. Add these lines in this order, after
any other environment setup:

```sh
export HWLOC_COMPONENTS=-gl
. /opt/openfoam14/etc/bashrc
```

The `HWLOC_COMPONENTS` setting works around hwloc/ParaView startup issues on
newer Ubuntu releases. Open a new terminal, or load the configuration in the
current terminal:

```sh
source ~/.bashrc
foamRun -help
command -v paraview
```

`foamRun -help` should print the OpenFOAM solver usage. Resolve any package or
MPI alternatives errors before continuing.

## 3. Install and start OpenFlow

Clone or download this repository, then run the root installer:

```sh
cd Openflow
./install.sh
```

The installer creates `backend/.venv`, installs `backend/requirements.txt`, and
installs the frontend npm dependencies. It does not install OpenFOAM or
ParaView; those are system packages installed in the previous step.

Start both application services:

```sh
./start.sh
```

OpenFlow opens `http://localhost:5173` in the default browser. The FastAPI
service listens on port 8000. Press `Ctrl+C` in the terminal running the
launcher to stop both services. The API health and environment status are
available at `http://127.0.0.1:8000/health` and
`http://127.0.0.1:8000/api/system/status`.

To add an optional KDE or other desktop-environment shortcut, run
`./install-desktop.sh` from the repository. It writes
`~/.local/share/applications/openflow.desktop` and points its `Exec` entry to
the resolved absolute path of this checkout's `start.sh`. The shortcut starts
both services in a terminal and opens the frontend in the browser.

## 4. Prepare an STL in Blender

1. Set Blender's scene units to Metric and model dimensions in meters. Keep the
   intended OpenFOAM model size; do not rely on an unapplied object scale.
2. Select the fluid-solid geometry and apply rotation and scale with
   **Object > Apply > Rotation & Scale**.
3. Check the mesh for non-manifold edges, holes, self-intersections, and
   flipped faces. The solid used for an external flow case should be watertight
   and manifold.
4. Use **File > Export > STL**. Export the selected model in binary STL format
   and retain the meter-scale dimensions.
5. Keep the exported filename simple, for example `airfoil.stl`.

OpenFlow accepts `.stl` files and stores uploads in the case's
`constant/triSurface` directory.

## 5. Create and configure a CFD case

1. In **Projects**, select **New project** and enter a descriptive case name.
   Case directory IDs are normalized, but short names without spaces are
   easiest to use in terminal commands.
2. Open the case. In **Model**, upload the STL file. Confirm that the geometry
   appears in the 3D viewport.
3. In **Boundaries**, set the computational domain around the model. Leave
   space upstream, downstream, and to the sides so the flow is not constrained
   by the domain boundary. The domain box and dimensions update in the
   viewport. STL coordinates are displayed without recentering; use
   **Fit & Center on Model** to derive a matching domain with two model lengths
   upstream and four downstream, then adjust the Domain Center coordinates if
   needed.
4. Choose a mesh resolution preset. Coarse uses a 0.2 m base cell size; Medium
   0.1 m; Fine 0.05 m; Ultra 0.025 m. Counts are estimated from domain length
   divided by base cell size. You can edit `Nx`, `Ny`, and `Nz` directly; doing
   so changes the preset to Custom. Review the estimated base cell count before
   building the mesh. With an STL loaded, set the surface refinement level
   from 1 to 4.
5. Open **Boundary Conditions**. Select each domain face in the panel or
   viewport, then assign its type:
   - **Velocity inlet** specifies a speed normal into the domain.
   - **Pressure inlet** specifies total pressure for compressible flow or
     kinematic pressure for incompressible flow.
   - **Outlet** specifies the outlet pressure. Unset defaults are 101325 Pa
     for compressible flow and 0 m²/s² for incompressible flow.
   - **Wall** applies a no-slip velocity condition.
6. Open **Simulation**. Select the flow regime. For incompressible flow, enter
   kinematic viscosity; for compressible flow, enter temperature. Set the
   simulation length in iterations or select a quick preset.
7. Select **Save** before starting. Review the displayed solver and settings,
   then select **Start simulation**. OpenFOAM creates the background mesh,
   partitions it across detected logical CPUs, runs `foamRun`, and reconstructs
   the results. Follow progress and errors in the live solver output panel.

For complex geometry, begin with a coarse mesh and a low surface refinement
level. Increase resolution only after checking cell count, mesh quality, and
available memory.

## 6. Inspect results in ParaView

When the simulation has completed:

1. Select **Open in ParaView** from the workspace. OpenFlow creates `case.foam`
   and launches the installed `paraview` application.
2. In ParaView, select the `case.foam` reader and click **Apply**.
3. Use the time controls to inspect the available solution times. Color the
   mesh by velocity magnitude or pressure.
4. Add filters such as **Slice**, **Stream Tracer**, or **Contour** to inspect
   flow structure. Click **Apply** after configuring each filter.
5. Save a ParaView state file if you want to preserve the visualization setup.

## Troubleshooting

- **Project path contains spaces:** OpenFOAM tools can reject case paths with
  whitespace. Use a simple project name without spaces and avoid moving a case
  into a directory with spaces.
- **OpenFOAM or ParaView status is red:** Check that
  `/opt/openfoam14/etc/bashrc` exists and `command -v paraview` returns a path.
  Open a new terminal after editing `~/.bashrc`.
- **hwloc or ParaView hangs during environment setup:** Set
  `export HWLOC_COMPONENTS=-gl` before sourcing
  `/opt/openfoam14/etc/bashrc`.
- **OpenMPI reports an allocation error:** OpenFlow launches MPI with
  `--use-hwthread-cpus --oversubscribe` and uses detected logical CPU cores.
  Confirm that OpenMPI is installed and that no incompatible MPI
  implementation overrides it.
- **`snappyHexMesh` cannot find `meshQualityDict`:** OpenFlow writes
  `system/meshQualityDict` with the OpenFOAM 14
  `caseDicts/mesh/generation/meshQualityDict.cfg` include. If the case was
  generated by an older OpenFlow version, save it again to regenerate its
  dictionaries.
- **STL import or snappy meshing fails:** Confirm that the STL is in meters,
  watertight, manifold, and positioned inside the computational domain. Start
  with lower surface refinement and inspect the solver log for the first
  OpenFOAM error.
- **The solver is slow or the machine becomes unresponsive:** Reduce `Nx`,
  `Ny`, and `Nz` or select a coarser preset. Parallel runs use the available
  logical CPUs, so large cases can consume substantial memory and processor
  time.
