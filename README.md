# OpenFlow

<p align="center">
  <img src="frontend/public/openflow-logo.svg" alt="OpenFlow logo" width="112" height="112" />
</p>

OpenFlow is a local CFD desktop web application for creating, meshing, running,
and inspecting OpenFOAM cases. Its interface uses a dark CAD-style workspace
with a Three.js viewport and live solver logs.

## Screenshots

### 3D CAD Workbench & Solver Telemetry
![OpenFlow 3D CAD Workbench](docs/Images/workspace.png)

### ParaView Post-Processing (`StreamTracer` & Surface Patch)
![ParaView Velocity Streamlines](docs/Images/paraview.png)

### Case Setup Workflow

| 1. Model Import & Transform | 2. Wind Tunnel & Mesh | 3. Boundary Conditions |
| :---: | :---: | :---: |
| ![Model Upload](docs/Images/model-upload.png) | ![Boundaries & Mesh](docs/Images/bounds.png) | ![Boundary Conditions](docs/Images/boundary-conditions.png) |


## Architecture

- `frontend/`: Vite, React, TypeScript, Tailwind CSS, and React Three Fiber.
- `backend/`: FastAPI API, case persistence, OpenFOAM 14 dictionary generation,
  and background solver jobs with Server-Sent Event logs and residual metrics.
- `docs/`: Ubuntu/Kubuntu setup, Blender STL export, and a complete simulation
  walkthrough.

Cases are stored under `~/OpenFlowProjects/<case_id>` by default. Set
`OPENFLOW_PROJECTS_DIR` to use another directory. Project IDs are normalized
to avoid spaces in OpenFOAM case paths.

## Quick start

1. Install OpenFOAM 14 and ParaView using the
   [setup and tutorial](docs/SETUP_AND_TUTORIAL.md).
2. From the repository root, install the application dependencies:

   ```sh
   ./install.sh
   ```

3. Start OpenFlow:

   ```sh
   ./start.sh
   ```

The launcher starts the API on port 8000 and Vite on port 5173, opens the
frontend in the default browser, and stops both services on `Ctrl+C`.
`install.sh` installs application dependencies; it does not install the
system-level OpenFOAM or ParaView packages.

## Requirements## Screenshots

### 3D CAD Workbench & Solver Telemetry
![OpenFlow 3D CAD Workbench](docs/Images/workspace.png)

### ParaView Post-Processing (`StreamTracer` & Surface Patch)
![ParaView Velocity Streamlines](docs/Images/paraview.png)

### Case Setup Workflow

| 1. Model Import & Transform | 2. Wind Tunnel & Mesh | 3. Boundary Conditions |
| :---: | :---: | :---: |
| ![Model Upload](docs/Images/model-upload.png) | ![Boundaries & Mesh](docs/Images/bounds.png) | ![Boundary Conditions](docs/Images/boundary-conditions.png) |

- Node.js 20.19+ or 22.12+ and npm.
- Python 3.12+ and `venv`.
- OpenFOAM 14 at `/opt/openfoam14/etc/bashrc` to run simulations.
- ParaView for interactive post-processing.

For development, run `npm run dev` from `frontend/` and
`.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` from
`backend/`. The frontend uses `/api` by default. Set `VITE_API_BASE_URL` to an
absolute API prefix when not using the Vite proxy; override the proxy target
with `VITE_API_PROXY_TARGET`.

The backend API documentation is available at `http://127.0.0.1:8000/docs`.
Simulation runs execute as background jobs and stream logs, status, and
per-step residual metrics over Server-Sent Events. The Simulation panel supports
steady-state and transient time modes for incompressible and compressible flow,
with a live logarithmic residual chart. The system status endpoint is
`GET /api/system/status`.

## Production build and tests

```sh
cd frontend
npm run build
cd ../backend
.venv/bin/python -m unittest discover -s tests
```

To preview the production frontend build, run `npm run preview` from
`frontend/`.

OpenFlow is distributed under the MIT License; see [LICENSE](LICENSE).

## API contract

Project and solver routes are prefixed with `/api`; the health check is
available at `/health`.

JSON endpoints return JSON; the geometry download endpoint returns STL bytes.
Project objects have the shape:

```json
{
  "id": "case-001",
  "name": "External aerodynamics",
  "path": "/cases/external-aerodynamics",
  "updatedAt": "2026-12-28T12:00:00.000Z",
  "status": "ready",
  "kinematicViscosity": 0.000015,
  "flowRegime": "incompressible",
  "temperatureK": 300,
  "iterations": 100,
  "endTime": 100,
  "writeInterval": 10,
  "timeMode": "steady",
  "transientEndTime": 1.0,
  "deltaT": 0.001,
  "maxCourant": 0.8,
  "writeIntervalSeconds": 0.1,
  "meshResolutionPreset": "medium",
  "baseCellSize": 0.1,
  "cellsX": 120,
  "cellsY": 40,
  "cellsZ": 40,
  "surfaceRefinementLevel": 2,
  "meshUrl": "/api/projects/case-001/geometry/model.stl",
  "domain": { "x": 12, "y": 4, "z": 4 },
  "domainCenter": { "x": 0, "y": 0, "z": 0 },
  "modelTransform": {
    "position": { "x": 0, "y": 0, "z": 0 },
    "rotation": { "x": 0, "y": 0, "z": 0 },
    "scale": { "x": 1, "y": 1, "z": 1 }
  },
  "boundaryConditions": {
    "minX": {
      "type": "velocity_inlet",
      "velocityMagnitude": 1,
      "pressure": null
    },
    "maxX": {
      "type": "outlet",
      "velocityMagnitude": 1,
      "pressure": null
    },
    "minY": { "type": "wall", "velocityMagnitude": 1, "pressure": null },
    "maxY": { "type": "wall", "velocityMagnitude": 1, "pressure": null },
    "minZ": { "type": "wall", "velocityMagnitude": 1, "pressure": null },
    "maxZ": { "type": "wall", "velocityMagnitude": 1, "pressure": null }
  }
}
```

- `GET /api/projects` returns a project array.
- `GET /api/system/status` reports OpenFOAM, ParaView, and logical CPU
  availability.
- `POST /api/projects` accepts `{ "name": string }` and returns a project.
- `GET /api/projects/:id` returns a project.
- `PATCH /api/projects/:id` accepts project fields to save and returns the updated project.
- `DELETE /api/projects/:id` deletes the project and returns a successful response.
- `POST /api/projects/:id/geometry` accepts multipart field `file` containing an STL.
- `POST /api/projects/:id/run` starts a solver job; `GET /api/jobs/:jobId/events`
  streams `log`, `status`, and structured `metrics` events as Server-Sent Events.
- `POST /api/projects/:id/open-paraview` creates `case.foam` and launches
  ParaView detached.

Project `status` is one of `ready`, `running`, `completed`, or `error`.
`kinematicViscosity` is configured directly in m²/s for incompressible runs.
`flowRegime` is `incompressible` or `compressible`; compressible cases use the
configured `temperatureK` for their inlet temperature. `timeMode` is `steady`
or `transient`. Steady cases use `iterations` and `writeInterval`; transient
cases use `transientEndTime`, `deltaT`, `maxCourant`, and
`writeIntervalSeconds`. The legacy `endTime` response field remains an alias
for `iterations` so existing clients and saved projects remain compatible.
Mesh presets use base cell sizes of 0.2, 0.1, 0.05, and 0.025 m for coarse,
medium, fine, and ultra respectively. Cell counts are rounded from domain
length divided by base cell size (with at least one cell per axis); custom
counts are saved directly. STL surface refinement levels range from 1 to 4.
Project `domain` dimensions are positive lengths in meters, and `domainCenter`
is the world-space center of those bounds. Boundary condition
keys are `minX`, `maxX`, `minY`, `maxY`, `minZ`, and `maxZ`; values may be
typed objects with `type` set to `velocity_inlet`, `pressure_inlet`, `outlet`,
`wall`, or `symmetry`. Velocity inlets use an inward-normal `velocityMagnitude`
in m/s. Pressure inlet and outlet values are in Pa for compressible cases and
m²/s² for incompressible cases; an unset pressure selects the regime default.

The app reports API and loading errors in the UI rather than substituting local
or fabricated project data.
