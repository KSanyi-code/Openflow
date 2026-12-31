import {
  Component,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { Canvas, useLoader, useThree } from '@react-three/fiber';
import {
  GizmoHelper,
  GizmoViewport,
  Grid,
  Html,
  OrbitControls,
} from '@react-three/drei';
import {
  BoxGeometry,
  DoubleSide,
  EdgesGeometry,
  Euler,
  Matrix4,
  Quaternion,
  Vector3,
} from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { OrbitControls as OrbitControlsImpl } from 'three-stdlib';
import {
  Activity,
  ArrowLeft,
  Axis3D,
  Check,
  Crosshair,
  Eye,
  EyeOff,
  ExternalLink,
  Layers3,
  LoaderCircle,
  Play,
  RotateCcw,
  Save,
  Server,
  SlidersHorizontal,
  Square,
  Terminal,
  Upload,
  Wind,
} from 'lucide-react';
import { Brand } from '../components/Brand';
import { ErrorNotice } from '../components/ErrorNotice';
import { ResidualChart, type ResidualPoint } from '../components/ResidualChart';
import { StatusBadge } from '../components/StatusBadge';
import { projectsApi, resolveApiUrl } from '../services/api';
import {
  type AeroForces,
  DOMAIN_FACES,
  type BoundaryCondition,
  type BoundaryConditionType,
  type BoundaryConditionMap,
  type DomainCenter,
  type DomainDimensions,
  type DomainFace,
  type FlowRegime,
  type MeshResolutionPreset,
  type ModelTransform,
  type Project,
  type TimeMode,
  type SolverJob,
  type SolverJobStatus,
  type SolverStatus,
} from '../types';

type Section = 'Model' | 'Boundaries' | 'Boundary Conditions' | 'Simulation' | 'View';

const sections: { label: Section; shortLabel: string; icon: typeof Layers3 }[] = [
  { label: 'Model', shortLabel: 'Model', icon: Layers3 },
  { label: 'Boundaries', shortLabel: 'Bounds', icon: Square },
  { label: 'Boundary Conditions', shortLabel: 'BCs', icon: SlidersHorizontal },
  { label: 'Simulation', shortLabel: 'Solver', icon: Activity },
  { label: 'View', shortLabel: 'View', icon: Eye },
];

interface SolverMetrics extends ResidualPoint {
  progressPercent: number;
  etaSeconds: number | null;
  courantMean?: number;
  courantMax?: number;
}

const faceLabels: Record<DomainFace, string> = {
  minX: 'X minimum',
  maxX: 'X maximum',
  minY: 'Y minimum',
  maxY: 'Y maximum',
  minZ: 'Z minimum',
  maxZ: 'Z maximum',
};

const conditionOptions: { value: BoundaryConditionType; label: string }[] = [
  { value: 'velocity_inlet', label: 'Velocity inlet' },
  { value: 'pressure_inlet', label: 'Pressure inlet' },
  { value: 'outlet', label: 'Outlet' },
  { value: 'wall', label: 'Wall' },
  { value: 'symmetry', label: 'Symmetry' },
];

const meshResolutionOptions: {
  value: MeshResolutionPreset;
  label: string;
  baseCellSize?: number;
}[] = [
  { value: 'coarse', label: 'Coarse', baseCellSize: 0.2 },
  { value: 'medium', label: 'Medium', baseCellSize: 0.1 },
  { value: 'fine', label: 'Fine', baseCellSize: 0.05 },
  { value: 'ultra', label: 'Ultra', baseCellSize: 0.025 },
  { value: 'custom', label: 'Custom' },
];

function calculateCellCounts(
  domain: DomainDimensions,
  baseCellSize: number,
): Pick<Project, 'cellsX' | 'cellsY' | 'cellsZ'> {
  const countForLength = (length: number) =>
    Math.max(1, Math.round(length / baseCellSize));
  return {
    cellsX: countForLength(domain.x),
    cellsY: countForLength(domain.y),
    cellsZ: countForLength(domain.z),
  };
}

function DomainBox({
  domain,
  center,
  selectedFace,
  wireframe,
  onFaceSelect,
}: {
  domain: DomainDimensions;
  center: DomainCenter;
  selectedFace: DomainFace | null;
  wireframe: boolean;
  onFaceSelect?: (face: DomainFace) => void;
}) {
  const box = useMemo(
    () => new BoxGeometry(domain.x, domain.y, domain.z),
    [domain.x, domain.y, domain.z],
  );
  const edges = useMemo(() => new EdgesGeometry(box), [box]);

  useEffect(
    () => () => {
      box.dispose();
      edges.dispose();
    },
    [box, edges],
  );

  return (
    <group position={[center.x, center.y, center.z]}>
      <mesh
        geometry={box}
        onPointerDown={(event) => {
          if (!onFaceSelect || !event.face) return;
          event.stopPropagation();
          const normal = event.face.normal;
          const face =
            Math.abs(normal.x) > 0.5
              ? normal.x > 0
                ? 'maxX'
                : 'minX'
              : Math.abs(normal.y) > 0.5
                ? normal.y > 0
                  ? 'maxY'
                  : 'minY'
                : normal.z > 0
                  ? 'maxZ'
                  : 'minZ';
          onFaceSelect(face);
        }}
      >
        <meshBasicMaterial
          color="#3b82a0"
          transparent
          opacity={wireframe ? 0.025 : 0.008}
          side={DoubleSide}
          depthWrite={false}
        />
      </mesh>
      <lineSegments geometry={edges}>
        <lineBasicMaterial
          color={wireframe ? '#58b9d3' : '#4b7283'}
          transparent
          opacity={wireframe ? 1 : 0.65}
        />
      </lineSegments>
      {selectedFace && (
        <FaceHighlight face={selectedFace} domain={domain} />
      )}
    </group>
  );
}

function FaceHighlight({
  face,
  domain,
}: {
  face: DomainFace;
  domain: DomainDimensions;
}) {
  const half = { x: domain.x / 2, y: domain.y / 2, z: domain.z / 2 };
  const positions: Record<DomainFace, [number, number, number]> = {
    minX: [-half.x, 0, 0],
    maxX: [half.x, 0, 0],
    minY: [0, -half.y, 0],
    maxY: [0, half.y, 0],
    minZ: [0, 0, -half.z],
    maxZ: [0, 0, half.z],
  };
  const rotations: Record<DomainFace, [number, number, number]> = {
    minX: [0, Math.PI / 2, 0],
    maxX: [0, Math.PI / 2, 0],
    minY: [Math.PI / 2, 0, 0],
    maxY: [Math.PI / 2, 0, 0],
    minZ: [0, 0, 0],
    maxZ: [0, 0, 0],
  };
  const sizes: Record<DomainFace, [number, number]> = {
    minX: [domain.z, domain.y],
    maxX: [domain.z, domain.y],
    minY: [domain.x, domain.z],
    maxY: [domain.x, domain.z],
    minZ: [domain.x, domain.y],
    maxZ: [domain.x, domain.y],
  };

  return (
    <mesh position={positions[face]} rotation={rotations[face]}>
      <planeGeometry args={sizes[face]} />
      <meshBasicMaterial
        color="#22d3ee"
        transparent
        opacity={0.28}
        side={DoubleSide}
        depthWrite={false}
      />
    </mesh>
  );
}

function StlModel({
  url,
}: {
  url: string;
}) {
  const loadedGeometry = useLoader(STLLoader, url);
  const geometry = useMemo(() => {
    const rawGeometry = loadedGeometry.clone();
    rawGeometry.computeBoundingBox();
    const bounds = rawGeometry.boundingBox;
    if (!bounds) {
      rawGeometry.dispose();
      throw new Error('The STL file does not contain a valid mesh.');
    }
    return rawGeometry;
  }, [loadedGeometry]);

  useEffect(() => () => geometry.dispose(), [geometry]);

  return (
    <mesh geometry={geometry} scale={[1, 1, 1]} castShadow receiveShadow>
      <meshStandardMaterial
        color="#a8b5c2"
        metalness={0.52}
        roughness={0.38}
        side={DoubleSide}
      />
    </mesh>
  );
}

function ForceArrow({
  center,
  direction,
  coefficient,
  forceNewton,
  color,
  label,
  modelSize,
}: {
  center: Vector3;
  direction: Vector3;
  coefficient: number;
  forceNewton: number;
  color: string;
  label: string;
  modelSize: number;
}) {
  const magnitude = Math.abs(coefficient);
  const normalized = Math.min(1, Math.log10(1 + magnitude * 10) / 2);
  const length = Math.max(
    modelSize * 0.35,
    Math.min(modelSize * 1.8, modelSize * (0.55 + normalized * 0.65)),
  );
  const quaternion = useMemo(() => {
    const yAxis = new Vector3(0, 1, 0);
    return new Quaternion().setFromUnitVectors(yAxis, direction.clone().normalize());
  }, [direction]);

  return (
    <group position={center} quaternion={quaternion}>
      <mesh position={[0, length / 2, 0]} castShadow>
        <cylinderGeometry args={[modelSize * 0.018, modelSize * 0.018, length, 12]} />
        <meshStandardMaterial color={color} metalness={0.25} roughness={0.35} />
      </mesh>
      <mesh position={[0, length + modelSize * 0.09, 0]} castShadow>
        <coneGeometry args={[modelSize * 0.07, modelSize * 0.18, 16]} />
        <meshStandardMaterial color={color} metalness={0.25} roughness={0.35} />
      </mesh>
      <Html position={[0, length + modelSize * 0.18, 0]} center distanceFactor={12}>
        <div className="whitespace-nowrap rounded border border-[#34414b] bg-[#0d1116]/95 px-2 py-1 text-[9px] leading-4 text-slate-200 shadow-xl">
          <div className="font-medium" style={{ color }}>{label}</div>
          <div className="mono text-slate-400">
            {Math.abs(forceNewton).toFixed(2)} N
          </div>
        </div>
      </Html>
    </group>
  );
}

function AeroForceArrows({
  url,
  aeroForces,
  modelTransform,
  domain,
}: {
  url: string;
  aeroForces: AeroForces;
  modelTransform: ModelTransform;
  domain: DomainDimensions;
}) {
  const loadedGeometry = useLoader(STLLoader, url);
  const geometryState = useMemo(() => {
    const geometry = loadedGeometry.clone();
    geometry.computeBoundingBox();
    const bounds = geometry.boundingBox;
    if (!bounds) {
      geometry.dispose();
      throw new Error('The STL file does not contain a valid mesh.');
    }
    const center = bounds.getCenter(new Vector3());
    const size = bounds.getSize(new Vector3());
    const matrix = new Matrix4().compose(
      new Vector3(
        modelTransform.position.x,
        modelTransform.position.y,
        modelTransform.position.z,
      ),
      new Quaternion().setFromEuler(
        new Euler(
          (modelTransform.rotation.x * Math.PI) / 180,
          (modelTransform.rotation.y * Math.PI) / 180,
          (modelTransform.rotation.z * Math.PI) / 180,
          'XYZ',
        ),
      ),
      new Vector3(
        modelTransform.scale.x,
        modelTransform.scale.y,
        modelTransform.scale.z,
      ),
    );
    center.applyMatrix4(matrix);
    const modelSize = Math.max(
      0.12,
      Math.min(
        Math.max(domain.x, domain.y, domain.z) * 0.18,
        Math.max(size.x, size.y, size.z) * 0.28,
      ),
    );
    geometry.dispose();
    return { center, modelSize };
  }, [loadedGeometry, modelTransform, domain]);

  const liftDirection = new Vector3(0, 0, aeroForces.cl < 0 ? -1 : 1);
  const sideDirection = new Vector3(0, aeroForces.cs < 0 ? -1 : 1, 0);

  return (
    <>
      <ForceArrow
        center={geometryState.center}
        direction={new Vector3(1, 0, 0)}
        coefficient={aeroForces.cd}
        forceNewton={aeroForces.dragN}
        color="#f59e0b"
        label={`Drag Cd: ${aeroForces.cd.toFixed(3)}`}
        modelSize={geometryState.modelSize}
      />
      <ForceArrow
        center={geometryState.center.clone().add(new Vector3(0, 0, geometryState.modelSize * 0.08))}
        direction={liftDirection}
        coefficient={Math.abs(aeroForces.cl)}
        forceNewton={aeroForces.liftN}
        color={aeroForces.cl < 0 ? '#22d3ee' : '#34d399'}
        label={
          aeroForces.cl < 0
            ? `Downforce Cl: ${Math.abs(aeroForces.cl).toFixed(3)}`
            : `Lift Cl: ${aeroForces.cl.toFixed(3)}`
        }
        modelSize={geometryState.modelSize}
      />
      <ForceArrow
        center={geometryState.center.clone().add(new Vector3(0, geometryState.modelSize * 0.08, 0))}
        direction={sideDirection}
        coefficient={Math.abs(aeroForces.cs)}
        forceNewton={aeroForces.sideN}
        color="#a78bfa"
        label={`Side Cs: ${aeroForces.cs.toFixed(3)}`}
        modelSize={geometryState.modelSize}
      />
    </>
  );
}

function Viewport({
  domain,
  domainCenter,
  modelTransform,
  meshUrl,
  aeroForces,
  showForceVectors,
  selectedFace,
  wireframe,
  showGrid,
  showAxes,
  onFaceSelect,
}: {
  domain: DomainDimensions;
  domainCenter: DomainCenter;
  modelTransform: ModelTransform;
  meshUrl: string;
  aeroForces: AeroForces | null;
  showForceVectors: boolean;
  selectedFace: DomainFace | null;
  wireframe: boolean;
  showGrid: boolean;
  showAxes: boolean;
  onFaceSelect?: (face: DomainFace) => void;
}) {
  const [camera] = useState(() => ({
    position: [
      domainCenter.x + domain.x * 1.25,
      domainCenter.y + domain.y * 1.15,
      domainCenter.z + domain.z * 1.55,
    ] as [number, number, number],
    up: [0, 0, 1] as [number, number, number],
    fov: 42,
    near: 0.1,
    far: 10_000,
  }));
  return (
    <Canvas
      camera={camera}
      dpr={[1, 1.75]}
      gl={{ antialias: true, alpha: true }}
    >
      <color attach="background" args={['#0b0e12']} />
      <ambientLight intensity={0.72} />
      <directionalLight position={[5, 8, 7]} intensity={1.6} />
      <directionalLight position={[-5, 1, -4]} intensity={0.65} color="#70a9c2" />
      {showGrid && (
        <Grid
          position={[
            domainCenter.x,
            domainCenter.y,
            domainCenter.z - domain.z / 2 - 0.012,
          ]}
          rotation={[Math.PI / 2, 0, 0]}
          args={[30, 30]}
          cellSize={0.25}
          sectionSize={1.5}
          cellColor="#263039"
          sectionColor="#35414a"
          fadeDistance={150}
          fadeStrength={1.1}
          infiniteGrid
        />
      )}
      <DomainBox
        domain={domain}
        center={domainCenter}
        selectedFace={selectedFace}
        wireframe={wireframe}
        onFaceSelect={onFaceSelect}
      />
      {meshUrl && (
        <Suspense fallback={null}>
          <MeshErrorBoundary key={meshUrl} meshUrl={meshUrl}>
            <group
              position={[
                modelTransform.position.x,
                modelTransform.position.y,
                modelTransform.position.z,
              ]}
              rotation={[
                (modelTransform.rotation.x * Math.PI) / 180,
                (modelTransform.rotation.y * Math.PI) / 180,
                (modelTransform.rotation.z * Math.PI) / 180,
                'XYZ',
              ]}
              scale={[
                modelTransform.scale.x,
                modelTransform.scale.y,
                modelTransform.scale.z,
              ]}
            >
              <StlModel url={meshUrl} />
            </group>
          </MeshErrorBoundary>
        </Suspense>
      )}
      {meshUrl && aeroForces && showForceVectors && (
        <Suspense fallback={null}>
          <AeroForceArrows
            url={meshUrl}
            aeroForces={aeroForces}
            modelTransform={modelTransform}
            domain={domain}
          />
        </Suspense>
      )}
      <DomainOrbitControls center={domainCenter} />
      {showAxes && (
        <GizmoHelper alignment="bottom-right" margin={[76, 76]}>
          <GizmoViewport
            axisColors={['#e06c75', '#83b77b', '#6aa9d2']}
            labelColor="#cbd5e1"
          />
        </GizmoHelper>
      )}
    </Canvas>
  );
}

function DomainOrbitControls({ center }: { center: DomainCenter }) {
  const controls = useRef<OrbitControlsImpl>(null);
  const camera = useThree((state) => state.camera);
  const previousCenter = useRef(
    new Vector3(center.x, center.y, center.z),
  );
  const initialTarget = useRef<[number, number, number]>([
    center.x,
    center.y,
    center.z,
  ]);

  useEffect(() => {
    const nextCenter = new Vector3(center.x, center.y, center.z);
    const delta = nextCenter.clone().sub(previousCenter.current);
    camera.position.add(delta);
    if (controls.current) {
      controls.current.target.add(delta);
      controls.current.update();
    }
    previousCenter.current.copy(nextCenter);
  }, [camera, center.x, center.y, center.z]);

  return (
    <OrbitControls
      ref={controls}
      target={initialTarget.current}
      makeDefault
      enableDamping
      dampingFactor={0.08}
    />
  );
}

class MeshErrorBoundary extends Component<
  { children: ReactNode; meshUrl: string },
  { error: Error | null }
> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error(`Unable to load STL mesh from ${this.props.meshUrl}`, error);
  }

  render() {
    if (this.state.error) {
      return (
        <Html center>
          <div className="w-[260px] rounded border border-rose-900 bg-[#111216] p-3 text-center text-xs text-rose-200 shadow-xl">
            <div className="font-medium">Mesh could not be loaded</div>
            <div className="mono mt-1 break-all text-[9px] text-rose-300/70">
              {this.state.error.message}
            </div>
          </div>
        </Html>
      );
    }
    return this.props.children;
  }
}

function NumberField({
  label,
  value,
  onChange,
  allowNegative = false,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  allowNegative?: boolean;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
        {label}
      </span>
      <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
        <input
          type="number"
          min={allowNegative ? undefined : 0.01}
          step="0.1"
          value={value}
          onChange={(event) => onChange(Number(event.target.value))}
          className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
        />
        <span className="mono px-2 text-[10px] text-slate-600">m</span>
      </div>
    </label>
  );
}

function FaceRow({
  face,
  condition,
  selected,
  onSelect,
  onConditionChange,
}: {
  face: DomainFace;
  condition: BoundaryCondition;
  selected: boolean;
  onSelect: () => void;
  onConditionChange: (condition: BoundaryConditionType) => void;
}) {
  return (
    <div
      className={`flex items-center gap-2 rounded border p-2 transition ${
        selected
          ? 'border-cyan-800/80 bg-cyan-950/20'
          : 'border-[#252b32] bg-[#0d1014] hover:border-[#3a424c]'
      }`}
    >
      <button
        type="button"
        onClick={onSelect}
        className="flex min-w-0 flex-1 items-center gap-2 text-left"
      >
        <span
          className={`h-2 w-2 shrink-0 rounded-sm ${
            selected ? 'bg-cyan-400' : 'bg-slate-600'
          }`}
        />
        <span className="min-w-0">
          <span className="block text-[11px] font-medium text-slate-300">
            {faceLabels[face]}
          </span>
          <span className="mono block text-[9px] text-slate-600">{face}</span>
        </span>
      </button>
      <select
        aria-label={`${faceLabels[face]} boundary condition`}
        value={condition.type}
        onFocus={onSelect}
        onChange={(event) =>
          onConditionChange(event.target.value as BoundaryConditionType)
        }
        className="h-7 w-[126px] rounded border border-[#303741] bg-[#141920] px-1.5 text-[10px] text-slate-300 outline-none focus:border-cyan-800"
      >
        {conditionOptions.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

export function WorkspacePage({
  project,
  onBack,
  onProjectUpdate,
}: {
  project: Project;
  onBack: () => void;
  onProjectUpdate: (project: Project) => void;
}) {
  const [section, setSection] = useState<Section>('Model');
  const [domain, setDomain] = useState<DomainDimensions>(
    project.domain ?? { x: 12, y: 4, z: 4 },
  );
  const [domainCenter, setDomainCenter] = useState<DomainCenter>(
    project.domainCenter ?? { x: 0, y: 0, z: 0 },
  );
  const [modelTransform, setModelTransform] = useState<ModelTransform>(
    project.modelTransform ?? {
      position: { x: 0, y: 0, z: 0 },
      rotation: { x: 0, y: 0, z: 0 },
      scale: { x: 1, y: 1, z: 1 },
    },
  );
  const [uniformScaleLocked, setUniformScaleLocked] = useState(
    modelTransform.scale.x === modelTransform.scale.y &&
      modelTransform.scale.y === modelTransform.scale.z,
  );
  const [meshUrl, setMeshUrl] = useState(project.meshUrl ?? '');
  const [conditions, setConditions] = useState<BoundaryConditionMap>(
    project.boundaryConditions ?? {},
  );
  const [kinematicViscosity, setKinematicViscosity] = useState(
    project.kinematicViscosity ?? 1.5e-5,
  );
  const [flowRegime, setFlowRegime] = useState<FlowRegime>(
    project.flowRegime ?? 'incompressible',
  );
  const [temperatureK, setTemperatureK] = useState(project.temperatureK ?? 300);
  const [referenceArea] = useState(project.referenceArea ?? null);
  const [referenceLength] = useState(project.referenceLength ?? null);
  const [aeroForces, setAeroForces] = useState<AeroForces | null>(
    project.aeroForces ?? null,
  );
  const [timeMode, setTimeMode] = useState<TimeMode>(project.timeMode ?? 'steady');
  const [iterations, setIterations] = useState(
    project.iterations ?? project.endTime ?? 100,
  );
  const [writeInterval, setWriteInterval] = useState(project.writeInterval ?? 10);
  const [transientEndTime, setTransientEndTime] = useState(
    project.transientEndTime ?? 1.0,
  );
  const [deltaT, setDeltaT] = useState(project.deltaT ?? 0.001);
  const [maxCourant, setMaxCourant] = useState(project.maxCourant ?? 0.8);
  const [writeIntervalSeconds, setWriteIntervalSeconds] = useState(
    project.writeIntervalSeconds ?? 0.1,
  );
  const [meshResolutionPreset, setMeshResolutionPreset] =
    useState<MeshResolutionPreset>(project.meshResolutionPreset ?? 'medium');
  const initialBaseCellSize =
    project.baseCellSize ??
    meshResolutionOptions.find(
      (option) => option.value === (project.meshResolutionPreset ?? 'medium'),
    )?.baseCellSize ??
    0.1;
  const [baseCellSize, setBaseCellSize] = useState(initialBaseCellSize);
  const initialCellCounts = calculateCellCounts(domain, initialBaseCellSize);
  const [cellsX, setCellsX] = useState(project.cellsX ?? initialCellCounts.cellsX);
  const [cellsY, setCellsY] = useState(project.cellsY ?? initialCellCounts.cellsY);
  const [cellsZ, setCellsZ] = useState(project.cellsZ ?? initialCellCounts.cellsZ);
  const [surfaceRefinementLevel, setSurfaceRefinementLevel] = useState(
    project.surfaceRefinementLevel ?? 2,
  );
  const [selectedFace, setSelectedFace] = useState<DomainFace>('minX');
  const [wireframe, setWireframe] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [showAxes, setShowAxes] = useState(true);
  const [showForceVectors, setShowForceVectors] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(Boolean(project.domain));
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [fittingDomain, setFittingDomain] = useState(false);
  const [solverJob, setSolverJob] = useState<SolverJob | null>(null);
  const [solverJobStatus, setSolverJobStatus] = useState<SolverJobStatus | null>(
    null,
  );
  const [solverLogs, setSolverLogs] = useState<string[]>([]);
  const [solverMetrics, setSolverMetrics] = useState<SolverMetrics[]>([]);
  const [solverProgress, setSolverProgress] = useState<SolverMetrics | null>(null);
  const [caseStatus, setCaseStatus] = useState<SolverStatus>(project.status);
  const [paraviewPid, setParaviewPid] = useState<number | null>(null);
  const hasValidCellCounts = [cellsX, cellsY, cellsZ].every(
    (count) => Number.isSafeInteger(count) && count >= 1,
  );
  const estimatedBaseCellCount = hasValidCellCounts
    ? BigInt(cellsX) * BigInt(cellsY) * BigInt(cellsZ)
    : null;
  const exceedsCellWarningThreshold =
    estimatedBaseCellCount !== null &&
    estimatedBaseCellCount > BigInt(1_500_000);
  const targetSimulationTime =
    timeMode === 'steady' ? iterations : transientEndTime;

  useEffect(() => {
    if (!solverJob) return;
    const stream = new EventSource(resolveApiUrl(solverJob.eventsUrl));
    const onLog = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as {
        line?: string;
      };
      if (payload.line) {
        setSolverLogs((current) => [...current.slice(-499), payload.line!]);
      }
    };
    const onStatus = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as {
        status?: SolverJobStatus;
      };
      if (!payload.status) return;
      setSolverJobStatus(payload.status);
      if (payload.status === 'running') setCaseStatus('running');
      if (payload.status === 'completed') setCaseStatus('completed');
      if (payload.status === 'failed') setCaseStatus('error');
      if (payload.status === 'completed' || payload.status === 'failed') {
        stream.close();
      }
    };
    const onReset = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as {
        message?: string;
      };
      if (payload.message) {
        setSolverLogs((current) => [...current, `[openflow] ${payload.message}`]);
      }
    };
    const onMetrics = (event: Event) => {
      const payload = JSON.parse((event as MessageEvent<string>).data) as
        Partial<SolverMetrics> & { aeroForces?: AeroForces };
      if (payload.aeroForces) {
        setAeroForces(payload.aeroForces);
        setShowForceVectors(true);
      }
      if (
        typeof payload.time !== 'number' ||
        typeof payload.progressPercent !== 'number' ||
        !payload.residuals
      ) {
        return;
      }
      const point = payload as SolverMetrics;
      setSolverMetrics((current) => [...current, point]);
      setSolverProgress(point);
    };
    stream.addEventListener('log', onLog);
    stream.addEventListener('status', onStatus);
    stream.addEventListener('reset', onReset);
    stream.addEventListener('metrics', onMetrics);
    stream.onerror = () => {
      if (stream.readyState === EventSource.CLOSED) {
        setError('The solver log stream closed before the job finished.');
      }
    };
    return () => stream.close();
  }, [solverJob]);

  function updateDomain(axis: keyof DomainDimensions, value: number) {
    const updatedDomain = { ...domain, [axis]: value };
    setDomain(updatedDomain);
    if (meshResolutionPreset !== 'custom') {
      const counts = calculateCellCounts(updatedDomain, baseCellSize);
      setCellsX(counts.cellsX);
      setCellsY(counts.cellsY);
      setCellsZ(counts.cellsZ);
    }
    setCaseStatus('ready');
    setSaved(false);
  }

  function updateDomainCenter(axis: keyof DomainCenter, value: number) {
    setDomainCenter((current) => ({ ...current, [axis]: value }));
    setCaseStatus('ready');
    setSaved(false);
  }

  function updateModelTransform(
    component: 'position' | 'rotation' | 'scale',
    axis: keyof DomainCenter,
    value: number,
  ) {
    setModelTransform((current) => {
      const updatedComponent =
        component === 'scale' && uniformScaleLocked
          ? { x: value, y: value, z: value }
          : { ...current[component], [axis]: value };
      return { ...current, [component]: updatedComponent };
    });
    setCaseStatus('ready');
    setSaved(false);
  }

  function resetModelTransform() {
    setModelTransform({
      position: { x: 0, y: 0, z: 0 },
      rotation: { x: 0, y: 0, z: 0 },
      scale: { x: 1, y: 1, z: 1 },
    });
    setUniformScaleLocked(true);
    setCaseStatus('ready');
    setSaved(false);
  }

  async function fitAndCenterOnModel() {
    if (!meshUrl.trim()) {
      setError('Load an STL mesh before fitting the domain.');
      return;
    }

    setFittingDomain(true);
    setError(null);
    let geometry: ReturnType<STLLoader['parse']> | undefined;
    try {
      const loader = new STLLoader();
      geometry = await loader.loadAsync(resolveApiUrl(meshUrl.trim()));
      const rotation = new Euler(
        (modelTransform.rotation.x * Math.PI) / 180,
        (modelTransform.rotation.y * Math.PI) / 180,
        (modelTransform.rotation.z * Math.PI) / 180,
        'XYZ',
      );
      geometry.applyMatrix4(
        new Matrix4().compose(
          new Vector3(
            modelTransform.position.x,
            modelTransform.position.y,
            modelTransform.position.z,
          ),
          new Quaternion().setFromEuler(rotation),
          new Vector3(
            modelTransform.scale.x,
            modelTransform.scale.y,
            modelTransform.scale.z,
          ),
        ),
      );
      geometry.computeBoundingBox();
      const bounds = geometry.boundingBox;
      if (!bounds) {
        throw new Error('The STL file does not contain a valid mesh.');
      }

      const modelLength = bounds.max.x - bounds.min.x;
      const modelWidth = bounds.max.y - bounds.min.y;
      const modelHeight = bounds.max.z - bounds.min.z;
      if (modelLength <= 0) {
        throw new Error('The STL must have a positive extent along the X axis.');
      }

      const sidePadding = Math.max(modelLength * 0.1, 0.25);
      const widthPadding = Math.max(modelWidth * 0.5, sidePadding);
      const heightPadding = Math.max(modelHeight * 0.5, sidePadding);
      const fittedDomain = {
        x: modelLength * 7,
        y: Math.max(modelWidth + widthPadding * 2, 2 * sidePadding),
        z: Math.max(modelHeight + heightPadding * 2, 2 * sidePadding),
      };
      const fittedCenter = {
        x: (bounds.min.x - 2 * modelLength + bounds.max.x + 4 * modelLength) / 2,
        y: (bounds.min.y + bounds.max.y) / 2,
        z: (bounds.min.z + bounds.max.z) / 2,
      };

      setDomain(fittedDomain);
      setDomainCenter(fittedCenter);
      if (meshResolutionPreset !== 'custom') {
        const counts = calculateCellCounts(fittedDomain, baseCellSize);
        setCellsX(counts.cellsX);
        setCellsY(counts.cellsY);
        setCellsZ(counts.cellsZ);
      }
      setCaseStatus('ready');
      setSaved(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to fit domain to STL.');
    } finally {
      geometry?.dispose();
      setFittingDomain(false);
    }
  }

  function selectMeshResolution(preset: MeshResolutionPreset) {
    setMeshResolutionPreset(preset);
    const selectedOption = meshResolutionOptions.find(
      (option) => option.value === preset,
    );
    if (selectedOption?.baseCellSize !== undefined) {
      setBaseCellSize(selectedOption.baseCellSize);
      const counts = calculateCellCounts(domain, selectedOption.baseCellSize);
      setCellsX(counts.cellsX);
      setCellsY(counts.cellsY);
      setCellsZ(counts.cellsZ);
    }
    setCaseStatus('ready');
    setSaved(false);
  }

  function updateCellCount(axis: 'x' | 'y' | 'z', value: number) {
    if (axis === 'x') setCellsX(value);
    if (axis === 'y') setCellsY(value);
    if (axis === 'z') setCellsZ(value);
    setMeshResolutionPreset('custom');
    setCaseStatus('ready');
    setSaved(false);
  }

  function currentCondition(face: DomainFace): BoundaryCondition {
    return (
      conditions[face] ?? {
        type: 'wall',
        velocityMagnitude: 1,
        pressure: null,
      }
    );
  }

  function updateConditionType(
    face: DomainFace,
    type: BoundaryConditionType,
  ) {
    setConditions((current) => ({
      ...current,
      [face]: {
        ...(current[face] ?? {
          type: 'wall',
          velocityMagnitude: 1,
          pressure: null,
        }),
        type,
      },
    }));
    setSelectedFace(face);
    setCaseStatus('ready');
    setSaved(false);
  }

  function updateBoundaryValue(
    face: DomainFace,
    values: Partial<Pick<BoundaryCondition, 'velocityMagnitude' | 'pressure'>>,
  ) {
    setConditions((current) => ({
      ...current,
      [face]: {
        ...(current[face] ?? {
          type: 'wall',
          velocityMagnitude: 1,
          pressure: null,
        }),
        ...values,
      },
    }));
    setCaseStatus('ready');
    setSaved(false);
  }

  function updateIterations(value: number) {
    setIterations(value);
    setCaseStatus('ready');
    setSaved(false);
  }

  async function save(): Promise<boolean> {
    if (Object.values(domain).some((value) => !Number.isFinite(value) || value <= 0)) {
      setError('Domain dimensions must be greater than zero.');
      return false;
    }
    if (Object.values(domainCenter).some((value) => !Number.isFinite(value))) {
      setError('Domain center coordinates must be finite numbers.');
      return false;
    }
    if (
      Object.values(modelTransform.position).some((value) => !Number.isFinite(value)) ||
      Object.values(modelTransform.rotation).some((value) => !Number.isFinite(value)) ||
      Object.values(modelTransform.scale).some(
        (value) => !Number.isFinite(value) || value <= 0,
      )
    ) {
      setError('Model transform values must be finite and scale values must be positive.');
      return false;
    }
    if (!Number.isFinite(kinematicViscosity) || kinematicViscosity <= 0) {
      setError('Kinematic viscosity must be greater than zero.');
      return false;
    }
    if (!Number.isFinite(temperatureK) || temperatureK <= 0) {
      setError('Temperature must be greater than zero kelvin.');
      return false;
    }
    if (timeMode === 'steady') {
      if (!Number.isInteger(iterations) || iterations < 1) {
        setError('Simulation length must be a positive whole number of iterations.');
        return false;
      }
      if (!Number.isInteger(writeInterval) || writeInterval < 1) {
        setError('Write interval must be a positive whole number of iterations.');
        return false;
      }
    } else if (
      [transientEndTime, deltaT, maxCourant, writeIntervalSeconds].some(
        (value) => !Number.isFinite(value) || value <= 0,
      )
    ) {
      setError('Transient time settings must be finite values greater than zero.');
      return false;
    }
    if (
      !hasValidCellCounts ||
      !Number.isFinite(baseCellSize) ||
      baseCellSize <= 0
    ) {
      setError('Mesh resolution must use positive cell counts and cell size.');
      return false;
    }
    if (
      !Number.isInteger(surfaceRefinementLevel) ||
      surfaceRefinementLevel < 1 ||
      surfaceRefinementLevel > 4
    ) {
      setError('Surface refinement level must be an integer from 1 to 4.');
      return false;
    }
    for (const [face, condition] of Object.entries(conditions)) {
      if (
        condition &&
        (!Number.isFinite(condition.velocityMagnitude) ||
          condition.velocityMagnitude < 0)
      ) {
        setError(`Velocity magnitude for ${face} must be zero or greater.`);
        return false;
      }
      if (
        condition?.pressure !== null &&
        condition?.pressure !== undefined &&
        !Number.isFinite(condition.pressure)
      ) {
        setError(`Pressure for ${face} must be a finite number.`);
        return false;
      }
    }
    setSaving(true);
    setError(null);
    try {
      const updated = await projectsApi.update(project.id, {
        domain,
        domainCenter,
        modelTransform,
        meshUrl,
        boundaryConditions: conditions,
        kinematicViscosity,
        flowRegime,
        temperatureK,
        referenceArea,
        referenceLength,
        iterations,
        writeInterval,
        timeMode,
        transientEndTime,
        deltaT,
        maxCourant,
        writeIntervalSeconds,
        meshResolutionPreset,
        baseCellSize,
        cellsX,
        cellsY,
        cellsZ,
        surfaceRefinementLevel,
      });
      onProjectUpdate(updated);
      setCaseStatus(updated.status);
      setSaved(true);
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to save project.');
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function uploadMesh(file: File) {
    if (!file.name.toLowerCase().endsWith('.stl')) {
      setError('Select an STL file to upload.');
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const uploaded = await projectsApi.uploadGeometry(project.id, file);
      setMeshUrl(uploaded.meshUrl);
      setCaseStatus('ready');
      setSaved(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to upload STL mesh.');
    } finally {
      setUploading(false);
    }
  }

  async function startSolver() {
    setError(null);
    const savedSuccessfully = await save();
    if (!savedSuccessfully) return;
    setSolverLogs([]);
    setSolverMetrics([]);
    setSolverProgress(null);
    setAeroForces(null);
    setSolverJobStatus('queued');
    try {
      const job = await projectsApi.startSolver(project.id);
      setSolverJob(job);
      setCaseStatus('running');
    } catch (cause) {
      setSolverJobStatus(null);
      setError(cause instanceof Error ? cause.message : 'Unable to start simulation.');
    }
  }

  async function openInParaView() {
    setError(null);
    try {
      const result = await projectsApi.openInParaView(project.id);
      setParaviewPid(result.pid);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to launch ParaView.');
    }
  }

  return (
    <main className="flex h-screen min-h-[600px] flex-col overflow-hidden bg-[#090b0e] text-slate-200">
      <header className="z-10 flex h-[54px] shrink-0 items-center justify-between border-b border-[#232930] bg-[#0d1014] px-4">
        <div className="flex min-w-0 items-center gap-4">
          <Brand />
          <div className="h-6 w-px bg-[#2b3139]" />
          <button
            type="button"
            onClick={onBack}
            className="flex items-center gap-1.5 text-xs text-slate-400 transition hover:text-slate-100"
          >
            <ArrowLeft size={14} />
            Projects
          </button>
          <span className="text-slate-700">/</span>
          <div className="min-w-0">
            <div className="truncate text-xs font-medium text-slate-200">
              {project.name}
            </div>
            <div className="mono truncate text-[9px] text-slate-600">
              {project.path}
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-3">
          <span className="hidden items-center gap-1.5 text-[10px] text-slate-500 sm:flex">
            {saving ? (
              <LoaderCircle size={12} className="animate-spin text-cyan-400" />
            ) : saved ? (
              <Check size={12} className="text-emerald-500" />
            ) : (
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" />
            )}
            {saving ? 'Saving' : saved ? 'All changes saved' : 'Unsaved changes'}
          </span>
          <StatusBadge status={caseStatus} />
          <button
            type="button"
            onClick={() => void save()}
            disabled={saving || saved}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-cyan-800 bg-cyan-950/70 px-3 text-[11px] font-medium text-cyan-200 transition hover:bg-cyan-900/70 disabled:border-[#303741] disabled:bg-[#161a20] disabled:text-slate-500"
          >
            <Save size={13} />
            Save
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[360px] shrink-0 border-r border-[#252b32] bg-[#0d1014]">
          <nav
            aria-label="Workspace sections"
            className="flex w-[54px] shrink-0 flex-col items-center gap-1 border-r border-[#232930] bg-[#0a0d10] py-3"
          >
            {sections.map(({ label, shortLabel, icon: Icon }) => (
              <button
                key={label}
                type="button"
                onClick={() => setSection(label)}
                title={label}
                aria-label={label}
                aria-current={section === label ? 'page' : undefined}
                className={`relative flex h-[48px] w-[46px] flex-col items-center justify-center gap-1 rounded text-[8px] transition ${
                  section === label
                    ? 'bg-[#182027] text-cyan-300'
                    : 'text-slate-600 hover:bg-[#151a20] hover:text-slate-300'
                }`}
              >
                {section === label && (
                  <span className="absolute bottom-2 left-0 h-5 w-[2px] rounded-r bg-cyan-400" />
                )}
                <Icon size={16} strokeWidth={1.7} />
                {shortLabel}
              </button>
            ))}
            <div className="mt-auto">
              <button
                type="button"
                aria-label="Workspace help"
                title="Workspace help"
                className="flex h-9 w-9 items-center justify-center rounded text-slate-600 hover:bg-[#151a20] hover:text-slate-300"
              >
                <Axis3D size={16} />
              </button>
            </div>
          </nav>

          <section className="scrollbar-thin min-w-0 flex-1 overflow-y-auto">
            <div className="flex h-[52px] items-center justify-between border-b border-[#222830] px-4">
              <div>
                <h1 className="text-xs font-semibold text-slate-200">{section}</h1>
                <p className="mt-0.5 text-[9px] text-slate-600">
                  {section === 'Model'
                    ? 'Geometry and mesh setup'
                    : section === 'Boundaries'
                      ? 'Computational domain'
                      : section === 'Boundary Conditions'
                        ? 'Face assignments'
                        : section === 'Simulation'
                          ? 'Solver configuration'
                          : 'Viewport controls'}
                </p>
              </div>
              <span className="mono text-[9px] text-slate-600">01 / 05</span>
            </div>
            <div className="space-y-5 p-4">
              {error && <ErrorNotice message={error} onDismiss={() => setError(null)} />}
              {section === 'Model' && (
                <>
                  <div>
                    <PanelHeading icon={<Layers3 size={13} />} title="Geometry" />
                    <label className="mt-3 block">
                      <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                        STL mesh URL
                      </span>
                      <input
                        value={meshUrl}
                        onChange={(event) => {
                          setMeshUrl(event.target.value);
                          setCaseStatus('ready');
                          setSaved(false);
                        }}
                        placeholder="/assets/model.stl"
                        className="mono h-9 w-full rounded border border-[#303741] bg-[#0c0f13] px-2.5 text-[11px] text-slate-300 outline-none placeholder:text-slate-700 focus:border-cyan-800"
                      />
                    </label>
                    <label className="mt-2 flex h-9 cursor-pointer items-center justify-center gap-2 rounded border border-[#303741] bg-[#141920] text-[11px] text-slate-300 transition hover:border-cyan-800 hover:text-cyan-200">
                      {uploading ? (
                        <LoaderCircle size={13} className="animate-spin" />
                      ) : (
                        <Upload size={13} />
                      )}
                      {uploading ? 'Uploading mesh…' : 'Upload STL mesh'}
                      <input
                        type="file"
                        accept=".stl,model/stl"
                        disabled={uploading}
                        className="sr-only"
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          event.target.value = '';
                          if (file) void uploadMesh(file);
                        }}
                      />
                    </label>
                    <p className="mt-2 text-[10px] leading-4 text-slate-600">
                      Upload an STL or enter a URL served by the backend.
                    </p>
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <div className="flex items-center justify-between gap-2">
                      <PanelHeading
                        icon={<Axis3D size={13} />}
                        title="Model transform"
                      />
                      <button
                        type="button"
                        onClick={resetModelTransform}
                        className="inline-flex h-7 items-center gap-1 rounded border border-[#303741] px-2 text-[9px] text-slate-400 transition hover:border-cyan-800 hover:text-cyan-200"
                      >
                        <RotateCcw size={11} />
                        Reset Transform
                      </button>
                    </div>
                    {(
                      [
                        ['position', 'Position', 'm'],
                        ['rotation', 'Rotation', 'deg'],
                        ['scale', 'Scale', '×'],
                      ] as const
                    ).map(([component, label, unit]) => (
                      <div className="mt-3" key={component}>
                        <div className="mb-1.5 flex items-center justify-between">
                          <span className="text-[9px] font-medium uppercase tracking-wider text-slate-500">
                            {label}
                          </span>
                          {component === 'scale' && (
                            <label className="flex cursor-pointer items-center gap-1.5 text-[9px] text-slate-500">
                              <input
                                type="checkbox"
                                checked={uniformScaleLocked}
                                onChange={(event) => {
                                  const locked = event.target.checked;
                                  setUniformScaleLocked(locked);
                                  if (locked) {
                                    const uniform = modelTransform.scale.x;
                                    setModelTransform((current) => ({
                                      ...current,
                                      scale: {
                                        x: uniform,
                                        y: uniform,
                                        z: uniform,
                                      },
                                    }));
                                  }
                                  setCaseStatus('ready');
                                  setSaved(false);
                                }}
                                className="accent-cyan-500"
                              />
                              Lock uniform scale
                            </label>
                          )}
                        </div>
                        <div className="grid grid-cols-3 gap-2">
                          {(['x', 'y', 'z'] as const).map((axis) => (
                            <label className="block" key={axis}>
                              <span className="mb-1 block mono text-[9px] uppercase text-slate-600">
                                {axis}
                              </span>
                              <div className="flex h-8 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                                <input
                                  type="number"
                                  step="any"
                                  min={component === 'scale' ? '0.000001' : undefined}
                                  value={modelTransform[component][axis]}
                                  onChange={(event) =>
                                    updateModelTransform(
                                      component,
                                      axis,
                                      Number(event.target.value),
                                    )
                                  }
                                  className="mono min-w-0 flex-1 bg-transparent px-2 text-[10px] text-slate-200 outline-none"
                                />
                                <span className="mono pr-1.5 text-[8px] text-slate-600">
                                  {unit}
                                </span>
                              </div>
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <PanelHeading icon={<Square size={13} />} title="Domain size" />
                    <div className="mt-3 grid grid-cols-3 gap-2">
                      <NumberField
                        label="Length X"
                        value={domain.x}
                        onChange={(value) => updateDomain('x', value)}
                      />
                      <NumberField
                        label="Width Y"
                        value={domain.y}
                        onChange={(value) => updateDomain('y', value)}
                      />
                      <NumberField
                        label="Height Z"
                        value={domain.z}
                        onChange={(value) => updateDomain('z', value)}
                      />
                    </div>
                  </div>
                  <div className="rounded border border-[#292f37] bg-[#11161b] p-3">
                    <div className="flex items-center gap-2 text-[10px] text-slate-400">
                      <Server size={13} className="text-slate-500" />
                      Geometry source
                    </div>
                    <div className="mono mt-2 break-all text-[10px] text-slate-600">
                      {meshUrl || 'No mesh assigned'}
                    </div>
                  </div>
                </>
              )}

              {section === 'Boundaries' && (
                <>
                  <div>
                    <PanelHeading icon={<Square size={13} />} title="Domain bounds" />
                    <p className="mt-2 text-[10px] leading-4 text-slate-500">
                      Set the extents of the computational region. The wireframe box updates
                      live in the viewport.
                    </p>
                    <div className="mt-4 space-y-3">
                      <NumberField
                        label="X axis length"
                        value={domain.x}
                        onChange={(value) => updateDomain('x', value)}
                      />
                      <NumberField
                        label="Y axis length"
                        value={domain.y}
                        onChange={(value) => updateDomain('y', value)}
                      />
                      <NumberField
                        label="Z axis length"
                        value={domain.z}
                        onChange={(value) => updateDomain('z', value)}
                      />
                    </div>
                    <div className="mt-4 border-t border-[#252b32] pt-4">
                      <PanelHeading
                        icon={<Crosshair size={13} />}
                        title="Domain center"
                      />
                      <div className="mt-3 grid grid-cols-3 gap-2">
                        <NumberField
                          label="Center X"
                          value={domainCenter.x}
                          allowNegative
                          onChange={(value) => updateDomainCenter('x', value)}
                        />
                        <NumberField
                          label="Center Y"
                          value={domainCenter.y}
                          allowNegative
                          onChange={(value) => updateDomainCenter('y', value)}
                        />
                        <NumberField
                          label="Center Z"
                          value={domainCenter.z}
                          allowNegative
                          onChange={(value) => updateDomainCenter('z', value)}
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => void fitAndCenterOnModel()}
                        disabled={!meshUrl.trim() || fittingDomain}
                        className="mt-3 flex h-9 w-full items-center justify-center gap-2 rounded border border-cyan-800/80 bg-cyan-950/30 text-[10px] font-medium text-cyan-200 transition hover:bg-cyan-900/40 disabled:cursor-not-allowed disabled:border-[#303741] disabled:bg-[#11161b] disabled:text-slate-600"
                      >
                        {fittingDomain ? (
                          <LoaderCircle size={13} className="animate-spin" />
                        ) : (
                          <Crosshair size={13} />
                        )}
                        {fittingDomain ? 'Fitting domain…' : 'Fit & Center on Model'}
                      </button>
                      <p className="mt-2 text-[9px] leading-4 text-slate-600">
                        Fits X bounds with 2 model lengths upstream and 4 downstream.
                      </p>
                    </div>
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <PanelHeading icon={<Layers3 size={13} />} title="Mesh resolution" />
                    <div className="mt-3 flex gap-1">
                      {meshResolutionOptions.map((option) => (
                        <button
                          type="button"
                          key={option.value}
                          onClick={() => selectMeshResolution(option.value)}
                          className={`h-7 min-w-0 flex-1 rounded border px-1 text-[9px] ${
                            meshResolutionPreset === option.value
                              ? 'border-cyan-800 bg-cyan-950/50 text-cyan-300'
                              : 'border-[#303741] bg-[#11161b] text-slate-500 hover:text-slate-300'
                          }`}
                        >
                          {option.label}
                        </button>
                      ))}
                    </div>
                    <div className="mt-2 flex items-center justify-between rounded border border-[#252b32] bg-[#0d1014] px-2.5 py-2 text-[10px]">
                      <span className="text-slate-500">Base cell size</span>
                      <span className="mono text-slate-300">
                        {baseCellSize.toPrecision(3)} m
                      </span>
                    </div>
                    <div className="mt-3 grid grid-cols-3 gap-2">
                      {([
                        ['x', 'Nx', cellsX],
                        ['y', 'Ny', cellsY],
                        ['z', 'Nz', cellsZ],
                      ] as const).map(([axis, label, value]) => (
                        <label className="block" key={axis}>
                          <span className="mb-1 block mono text-[9px] uppercase tracking-wider text-slate-500">
                            {label}
                          </span>
                          <input
                            type="number"
                            min="1"
                            step="1"
                            value={value}
                            onChange={(event) =>
                              updateCellCount(axis, Number(event.target.value))
                            }
                            className="mono h-8 w-full rounded border border-[#303741] bg-[#0c0f13] px-2 text-xs text-slate-200 outline-none focus:border-cyan-800"
                          />
                        </label>
                      ))}
                    </div>
                    <div className="mt-3 rounded border border-[#252b32] bg-[#0d1014] p-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[10px] text-slate-500">
                          Estimated base cell count
                        </span>
                        {exceedsCellWarningThreshold && (
                          <span className="rounded border border-amber-800/70 bg-amber-950/40 px-1.5 py-0.5 text-[8px] font-medium uppercase tracking-wider text-amber-300">
                            High cell count
                          </span>
                        )}
                      </div>
                      <div className="mono mt-1.5 text-[10px] text-slate-300">
                        {cellsX.toLocaleString()} × {cellsY.toLocaleString()} ×{' '}
                        {cellsZ.toLocaleString()} ={' '}
                        {estimatedBaseCellCount?.toLocaleString() ?? '—'}
                      </div>
                    </div>
                    {meshUrl.trim().toLowerCase().includes('.stl') && (
                      <label className="mt-3 block">
                        <span className="mb-1.5 flex items-center justify-between text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          <span>Surface refinement level</span>
                          <span className="mono text-cyan-300">
                            {surfaceRefinementLevel}
                          </span>
                        </span>
                        <input
                          type="range"
                          min="1"
                          max="4"
                          step="1"
                          value={surfaceRefinementLevel}
                          onChange={(event) => {
                            setSurfaceRefinementLevel(Number(event.target.value));
                            setCaseStatus('ready');
                            setSaved(false);
                          }}
                          className="h-2 w-full cursor-pointer accent-cyan-500"
                        />
                        <span className="mono flex justify-between text-[8px] text-slate-600">
                          <span>1</span>
                          <span>2</span>
                          <span>3</span>
                          <span>4</span>
                        </span>
                      </label>
                    )}
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <PanelHeading icon={<CrosshairIcon />} title="Domain faces" />
                    <div className="mt-3 space-y-1.5">
                      {DOMAIN_FACES.map((face) => (
                        <button
                          type="button"
                          key={face}
                          onClick={() => {
                            setSelectedFace(face);
                            setSection('Boundary Conditions');
                          }}
                          className="flex w-full items-center justify-between rounded border border-[#252b32] bg-[#0d1014] px-2.5 py-2 text-left hover:border-cyan-900"
                        >
                          <span className="text-[11px] text-slate-300">{faceLabels[face]}</span>
                          <span className="mono text-[9px] text-slate-600">{face}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                </>
              )}

              {section === 'Boundary Conditions' && (
                <>
                  <div className="rounded border border-cyan-900/50 bg-cyan-950/20 px-3 py-2.5 text-[10px] leading-4 text-cyan-200/80">
                    Select a face to highlight it in the 3D view, then assign its
                    boundary type. You can select a face here or click it in the viewport.
                  </div>
                  <div>
                    <PanelHeading icon={<WindIcon />} title="Face conditions" />
                    <div className="mt-3 space-y-2">
                      {DOMAIN_FACES.map((face) => (
                        <FaceRow
                          key={face}
                          face={face}
                          condition={currentCondition(face)}
                          selected={selectedFace === face}
                          onSelect={() => setSelectedFace(face)}
                          onConditionChange={(type) =>
                            updateConditionType(face, type)
                          }
                        />
                      ))}
                    </div>
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <div className="mono mb-2 text-[9px] uppercase tracking-wider text-slate-500">
                      Selected face
                    </div>
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-300">{faceLabels[selectedFace]}</span>
                      <span className="mono text-cyan-400">{selectedFace}</span>
                    </div>
                    {currentCondition(selectedFace).type === 'velocity_inlet' && (
                      <label className="mt-3 block">
                        <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          Inward normal velocity
                        </span>
                        <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                          <input
                            type="number"
                            min="0"
                            step="any"
                            value={currentCondition(selectedFace).velocityMagnitude}
                            onChange={(event) =>
                              updateBoundaryValue(selectedFace, {
                                velocityMagnitude: Number(event.target.value),
                              })
                            }
                            className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                          />
                          <span className="mono px-2 text-[10px] text-slate-600">
                            m/s
                          </span>
                        </div>
                      </label>
                    )}
                    {['pressure_inlet', 'outlet'].includes(
                      currentCondition(selectedFace).type,
                    ) && (
                      <label className="mt-3 block">
                        <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          {currentCondition(selectedFace).type === 'outlet'
                            ? 'Outlet pressure'
                            : flowRegime === 'compressible'
                              ? 'Inlet total pressure'
                              : 'Inlet pressure'}
                        </span>
                        <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                          <input
                            type="number"
                            step="any"
                            value={
                              currentCondition(selectedFace).pressure ??
                              (flowRegime === 'compressible' ? 101325 : 0)
                            }
                            onChange={(event) =>
                              updateBoundaryValue(selectedFace, {
                                pressure: Number(event.target.value),
                              })
                            }
                            className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                          />
                          <span className="mono px-2 text-[10px] text-slate-600">
                            {flowRegime === 'compressible' ? 'Pa' : 'm²/s²'}
                          </span>
                        </div>
                      </label>
                    )}
                  </div>
                </>
              )}

              {section === 'Simulation' && (
                <>
                  <div>
                    <PanelHeading icon={<Activity size={13} />} title="Solver status" />
                    <div className="mt-3 flex items-center justify-between rounded border border-[#292f37] bg-[#11161b] p-3">
                      <span className="text-[11px] text-slate-400">Current case</span>
                      <StatusBadge status={caseStatus} />
                    </div>
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <PanelHeading icon={<Settings2Icon />} title="Run configuration" />
                    <div className="mt-3 space-y-3">
                      <div>
                        <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          Simulation mode
                        </span>
                        <div className="grid grid-cols-2 rounded border border-[#303741] bg-[#0c0f13] p-0.5">
                          {([
                            ['steady', 'Steady-State'],
                            ['transient', 'Transient'],
                          ] as const).map(([mode, label]) => (
                            <button
                              type="button"
                              key={mode}
                              aria-pressed={timeMode === mode}
                              onClick={() => {
                                setTimeMode(mode);
                                setCaseStatus('ready');
                                setSaved(false);
                              }}
                              className={`h-7 rounded text-[10px] ${
                                timeMode === mode
                                  ? 'border border-cyan-800 bg-cyan-950/60 text-cyan-200'
                                  : 'text-slate-500 hover:text-slate-300'
                              }`}
                            >
                              {label}
                            </button>
                          ))}
                        </div>
                      </div>
                      <label className="block">
                        <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                          Flow regime
                        </span>
                        <select
                          value={flowRegime}
                          onChange={(event) => {
                            setFlowRegime(event.target.value as FlowRegime);
                            setCaseStatus('ready');
                            setSaved(false);
                          }}
                          className="h-9 w-full rounded border border-[#303741] bg-[#0c0f13] px-2.5 text-[11px] text-slate-300 outline-none focus:border-cyan-800"
                        >
                          <option value="incompressible">Incompressible</option>
                          <option value="compressible">Compressible</option>
                        </select>
                      </label>
                      {flowRegime === 'incompressible' && (
                        <label className="block">
                          <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                            Kinematic viscosity
                          </span>
                          <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                            <input
                              type="number"
                              min="0"
                              step="any"
                              value={kinematicViscosity}
                              onChange={(event) => {
                                setKinematicViscosity(Number(event.target.value));
                                setCaseStatus('ready');
                                setSaved(false);
                              }}
                              className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                            />
                            <span className="mono px-2 text-[10px] text-slate-600">
                              m²/s
                            </span>
                          </div>
                        </label>
                      )}
                      {flowRegime === 'compressible' && (
                        <label className="block">
                          <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                            Temperature (K)
                          </span>
                          <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                            <input
                              type="number"
                              min="0"
                              step="any"
                              value={temperatureK}
                              onChange={(event) => {
                                setTemperatureK(Number(event.target.value));
                                setCaseStatus('ready');
                                setSaved(false);
                              }}
                              className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                            />
                            <span className="mono px-2 text-[10px] text-slate-600">
                              K
                            </span>
                          </div>
                        </label>
                      )}
                      {timeMode === 'steady' ? (
                        <>
                        <label className="block">
                          <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                            Simulation length
                          </span>
                          <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                            <input
                              type="number"
                              min="1"
                              max="1000000000"
                              step="1"
                              value={iterations}
                              onChange={(event) =>
                                updateIterations(Number(event.target.value))
                              }
                              className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                            />
                            <span className="mono px-2 text-[10px] text-slate-600">
                              iterations
                            </span>
                          </div>
                        </label>
                        <div className="mt-2 flex gap-1.5">
                          {[100, 500, 1000, 2500].map((preset) => (
                            <button
                              type="button"
                              key={preset}
                              onClick={() => updateIterations(preset)}
                              className={`h-6 flex-1 rounded border mono text-[9px] ${
                                iterations === preset
                                  ? 'border-cyan-800 bg-cyan-950/50 text-cyan-300'
                                  : 'border-[#303741] bg-[#11161b] text-slate-500 hover:text-slate-300'
                              }`}
                            >
                              {preset}
                            </button>
                          ))}
                        </div>
                        <label className="block">
                          <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                            Write interval
                          </span>
                          <div className="flex h-9 items-center rounded border border-[#303741] bg-[#0c0f13] focus-within:border-cyan-800">
                            <input
                              type="number"
                              min="1"
                              step="1"
                              value={writeInterval}
                              onChange={(event) => {
                                setWriteInterval(Number(event.target.value));
                                setCaseStatus('ready');
                                setSaved(false);
                              }}
                              className="mono min-w-0 flex-1 bg-transparent px-2.5 text-xs text-slate-200 outline-none"
                            />
                            <span className="mono px-2 text-[10px] text-slate-600">
                              iterations
                            </span>
                          </div>
                        </label>
                        </>
                      ) : (
                        <>
                          {([
                            ['Duration (s)', transientEndTime, setTransientEndTime],
                            ['Initial time step (s)', deltaT, setDeltaT],
                            ['Max Courant number', maxCourant, setMaxCourant],
                            ['Save frame interval (s)', writeIntervalSeconds, setWriteIntervalSeconds],
                          ] as const).map(([label, value, setter]) => (
                            <label className="block" key={label}>
                              <span className="mb-1.5 block text-[10px] font-medium uppercase tracking-wider text-slate-500">
                                {label}
                              </span>
                              <input
                                type="number"
                                min="0"
                                step="any"
                                value={value}
                                onChange={(event) => {
                                  setter(Number(event.target.value));
                                  setCaseStatus('ready');
                                  setSaved(false);
                                }}
                                className="mono h-9 w-full rounded border border-[#303741] bg-[#0c0f13] px-2.5 text-xs text-slate-200 outline-none focus:border-cyan-800"
                              />
                            </label>
                          ))}
                          <p className="rounded border border-[#252b32] bg-[#0d1014] p-2.5 text-[9px] leading-4 text-slate-500">
                            Press Play in ParaView to animate the time-varying flow field.
                          </p>
                        </>
                      )}
                    </div>
                    <div className="mt-3 space-y-2 rounded border border-[#252b32] bg-[#0d1014] p-3">
                      <div className="flex justify-between text-[10px]">
                        <span className="text-slate-500">Application</span>
                        <span className="mono text-slate-300">foamRun</span>
                      </div>
                      <div className="flex justify-between text-[10px]">
                        <span className="text-slate-500">Solver</span>
                        <span className="mono text-slate-300">
                          {flowRegime === 'incompressible'
                            ? 'incompressibleFluid'
                            : 'fluid'}
                        </span>
                      </div>
                      <div className="flex justify-between text-[10px]">
                        <span className="text-slate-500">
                          {timeMode === 'steady' ? 'Iterations' : 'Duration'}
                        </span>
                        <span className="mono text-slate-300">
                          {timeMode === 'steady'
                            ? iterations
                            : `${transientEndTime} s`}
                        </span>
                      </div>
                      <div className="flex justify-between text-[10px]">
                        <span className="text-slate-500">Parallel workers</span>
                        <span className="mono text-slate-300">Detected CPU cores</span>
                      </div>
                    </div>
                  </div>
                  <div className="rounded border border-[#292f37] bg-[#11161b] p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
                        Solver progress
                      </span>
                      <span className="mono text-[10px] text-cyan-300">
                        {(solverProgress?.progressPercent ?? 0).toFixed(1)}%
                      </span>
                    </div>
                    <div
                      role="progressbar"
                      aria-label="Simulation progress"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={solverProgress?.progressPercent ?? 0}
                      className="mt-2 h-1.5 overflow-hidden rounded bg-[#252b32]"
                    >
                      <div
                        className="h-full rounded bg-cyan-500 transition-[width] duration-300"
                        style={{
                          width: `${solverProgress?.progressPercent ?? 0}%`,
                        }}
                      />
                    </div>
                    <div className="mono mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[9px] text-slate-500">
                      <span>
                        Time {solverProgress?.time.toPrecision(5) ?? '0'} /{' '}
                        {targetSimulationTime}
                        {timeMode === 'transient' ? ' s' : ' iter'}
                      </span>
                      <span>
                        ETA{' '}
                        {solverProgress?.etaSeconds == null
                          ? '—'
                          : `${Math.ceil(solverProgress.etaSeconds)} s`}
                      </span>
                      {timeMode === 'transient' &&
                        solverProgress?.courantMax !== undefined && (
                          <span className="rounded border border-amber-900/70 bg-amber-950/30 px-1.5 py-0.5 text-amber-300">
                            Max Courant {solverProgress.courantMax.toPrecision(3)}
                          </span>
                        )}
                    </div>
                  </div>
                  {aeroForces && (
                    <div className="grid grid-cols-3 gap-2">
                      <div className="rounded border border-amber-900/60 bg-amber-950/20 p-2">
                        <div className="text-[9px] uppercase tracking-wider text-amber-300/70">Cd</div>
                        <div className="mono mt-1 text-sm text-amber-300">{aeroForces.cd.toFixed(3)}</div>
                        <div className="mono mt-1 text-[9px] text-slate-500">{aeroForces.dragN.toFixed(2)} N</div>
                      </div>
                      <div className="rounded border border-cyan-900/60 bg-cyan-950/20 p-2">
                        <div className="text-[9px] uppercase tracking-wider text-cyan-300/70">
                          {aeroForces.cl < 0 ? 'Downforce Cl' : 'Lift Cl'}
                        </div>
                        <div className="mono mt-1 text-sm text-cyan-300">{aeroForces.cl.toFixed(3)}</div>
                        <div className="mono mt-1 text-[9px] text-slate-500">{aeroForces.liftN.toFixed(2)} N</div>
                      </div>
                      <div className="rounded border border-violet-900/60 bg-violet-950/20 p-2">
                        <div className="text-[9px] uppercase tracking-wider text-violet-300/70">Side Cs</div>
                        <div className="mono mt-1 text-sm text-violet-300">{aeroForces.cs.toFixed(3)}</div>
                        <div className="mono mt-1 text-[9px] text-slate-500">{aeroForces.sideN.toFixed(2)} N</div>
                      </div>
                    </div>
                  )}
                  <ResidualChart
                    points={solverMetrics}
                    xAxisLabel={
                      timeMode === 'steady' ? 'Iteration' : 'Time (s)'
                    }
                  />
                  <div className="rounded border border-[#292f37] bg-[#11161b] p-3">
                    <div className="flex items-center justify-between text-[10px]">
                      <span className="flex items-center gap-2 font-medium text-slate-300">
                        <Terminal size={13} className="text-slate-500" />
                        Solver output
                      </span>
                      {solverJobStatus && (
                        <span className="mono uppercase text-cyan-400">
                          {solverJobStatus}
                        </span>
                      )}
                    </div>
                    <div
                      aria-live="polite"
                      className="scrollbar-thin mono mt-2 max-h-40 min-h-16 overflow-y-auto rounded bg-[#080a0d] p-2 text-[9px] leading-4 text-slate-400"
                    >
                      {solverLogs.length ? (
                        solverLogs.map((line, index) => (
                          <div key={`${index}-${line}`} className="break-all">
                            {line || '\u00a0'}
                          </div>
                        ))
                      ) : (
                        <span className="text-slate-700">Waiting for solver output…</span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => void startSolver()}
                      disabled={caseStatus === 'running' || solverJobStatus === 'queued'}
                      className="mt-3 flex h-8 w-full items-center justify-center gap-2 rounded border border-cyan-800 bg-cyan-950/70 text-[10px] font-medium text-cyan-200 hover:bg-cyan-900/60"
                    >
                      {caseStatus === 'running' || solverJobStatus === 'queued' ? (
                        <LoaderCircle size={12} className="animate-spin" />
                      ) : (
                        <Play size={12} />
                      )}
                      {caseStatus === 'running' ? 'Simulation running' : 'Start simulation'}
                    </button>
                  </div>
                  <div className="rounded border border-[#292f37] bg-[#11161b] p-3">
                    <button
                      type="button"
                      onClick={() => void openInParaView()}
                      className="flex h-8 w-full items-center justify-center gap-2 rounded border border-[#343b45] bg-[#171b20] text-[10px] text-slate-300 transition hover:border-slate-500 hover:text-white"
                    >
                      <ExternalLink size={12} />
                      Open case in ParaView
                    </button>
                    {paraviewPid !== null && (
                      <div className="mono mt-2 text-center text-[9px] text-emerald-400">
                        ParaView started · PID {paraviewPid}
                      </div>
                    )}
                  </div>
                </>
              )}

              {section === 'View' && (
                <>
                  <div>
                    <PanelHeading icon={<Eye size={13} />} title="Viewport layers" />
                    <div className="mt-3 space-y-2">
                      <ToggleRow
                        label="Reference grid"
                        enabled={showGrid}
                        onToggle={() => setShowGrid((value) => !value)}
                      />
                      <ToggleRow
                        label="Coordinate gizmo"
                        enabled={showAxes}
                        onToggle={() => setShowAxes((value) => !value)}
                      />
                      <ToggleRow
                        label="Domain wireframe"
                        enabled={wireframe}
                        onToggle={() => setWireframe((value) => !value)}
                      />
                      <ToggleRow
                        label="Force Vectors"
                        enabled={showForceVectors}
                        onToggle={() => setShowForceVectors((value) => !value)}
                      />
                    </div>
                  </div>
                  <div className="border-t border-[#252b32] pt-4">
                    <PanelHeading icon={<CrosshairIcon />} title="Navigation" />
                    <div className="mt-2 space-y-2 text-[10px] leading-4 text-slate-500">
                      <div className="flex justify-between"><span>Orbit</span><span className="mono">Left drag</span></div>
                      <div className="flex justify-between"><span>Pan</span><span className="mono">Right drag</span></div>
                      <div className="flex justify-between"><span>Zoom</span><span className="mono">Scroll</span></div>
                    </div>
                  </div>
                </>
              )}
            </div>
          </section>
        </aside>

        <section className="relative flex min-w-0 flex-1 flex-col bg-[#0b0e12]">
          <div className="z-[1] flex h-10 shrink-0 items-center justify-between border-b border-[#222830] bg-[#0d1014]/95 px-4">
            <div className="flex items-center gap-2 text-[10px] text-slate-500">
              <span className="h-1.5 w-1.5 rounded-full bg-cyan-400" />
              Geometry viewport
              <span className="text-slate-700">/</span>
              <span className="mono text-slate-500">3D</span>
            </div>
            <div className="mono flex items-center gap-3 text-[9px] text-slate-600">
              <button
                type="button"
                onClick={() => setShowForceVectors((value) => !value)}
                disabled={!aeroForces}
                className="rounded border border-[#303741] bg-[#11161b] px-2 py-1 text-[9px] text-slate-400 hover:border-slate-500 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Force Vectors {showForceVectors ? 'On' : 'Off'}
              </button>
              <span>X {domain.x.toFixed(2)} m</span>
              <span>Y {domain.y.toFixed(2)} m</span>
              <span>Z {domain.z.toFixed(2)} m</span>
            </div>
          </div>
          <div className="relative min-h-0 flex-1">
            <Viewport
              domain={domain}
              domainCenter={domainCenter}
              modelTransform={modelTransform}
              meshUrl={meshUrl.trim() ? resolveApiUrl(meshUrl.trim()) : ''}
              aeroForces={aeroForces}
              showForceVectors={showForceVectors}
              selectedFace={section === 'Boundary Conditions' ? selectedFace : null}
              wireframe={wireframe}
              showGrid={showGrid}
              showAxes={showAxes}
              onFaceSelect={
                section === 'Boundary Conditions'
                  ? (face) => setSelectedFace(face)
                  : undefined
              }
            />
            {!meshUrl.trim() && (
              <div className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 text-center">
                <div className="mx-auto mb-2 flex h-10 w-10 items-center justify-center rounded border border-[#2b333c] bg-[#10151a]/80 text-slate-600">
                  <Layers3 size={18} />
                </div>
                <div className="mono text-[10px] text-slate-500">NO STL MESH LOADED</div>
                <div className="mt-1 text-[10px] text-slate-600">
                  Set a mesh URL in Model to render geometry
                </div>
              </div>
            )}
            <div className="pointer-events-none absolute left-4 top-4 rounded border border-[#282f37] bg-[#0d1116]/85 px-2.5 py-2 backdrop-blur">
              <div className="mono text-[9px] uppercase tracking-wider text-slate-600">
                Computational domain
              </div>
              <div className="mono mt-1.5 text-[10px] text-slate-400">
                {domain.x.toFixed(2)} × {domain.y.toFixed(2)} × {domain.z.toFixed(2)} m
              </div>
            </div>
            {section === 'Boundary Conditions' && (
              <div className="pointer-events-none absolute bottom-4 left-4 flex items-center gap-2 rounded border border-cyan-900/60 bg-[#0c171b]/90 px-2.5 py-2 text-[10px] text-cyan-200">
                <span className="h-2 w-2 rounded-sm bg-cyan-400" />
                {faceLabels[selectedFace]} selected
              </div>
            )}
            <div className="absolute bottom-4 right-4 flex items-center gap-1 rounded border border-[#2a3038] bg-[#11161b]/90 p-1">
              <button
                type="button"
                aria-label={wireframe ? 'Hide wireframe' : 'Show wireframe'}
                title="Toggle domain wireframe"
                onClick={() => setWireframe((value) => !value)}
                className={`flex h-7 w-7 items-center justify-center rounded ${wireframe ? 'bg-cyan-950 text-cyan-300' : 'text-slate-500 hover:text-slate-200'}`}
              >
                {wireframe ? <Eye size={13} /> : <EyeOff size={13} />}
              </button>
              <button
                type="button"
                aria-label={showGrid ? 'Hide reference grid' : 'Show reference grid'}
                title="Toggle reference grid"
                onClick={() => setShowGrid((value) => !value)}
                className={`flex h-7 w-7 items-center justify-center rounded ${showGrid ? 'bg-cyan-950 text-cyan-300' : 'text-slate-500 hover:text-slate-200'}`}
              >
                <Square size={13} />
              </button>
            </div>
          </div>
          <footer className="flex h-7 shrink-0 items-center justify-between border-t border-[#222830] bg-[#0d1014] px-3">
            <span className="mono text-[9px] text-slate-600">
              WORLD ORIGIN 0.000, 0.000, 0.000
            </span>
            <span className="mono flex items-center gap-3 text-[9px] text-slate-600">
              <span>UNITS: M</span>
              <span>PROJECTION: PERSPECTIVE</span>
            </span>
          </footer>
        </section>
      </div>
    </main>
  );
}

function PanelHeading({
  icon,
  title,
}: {
  icon: ReactNode;
  title: string;
}) {
  return (
    <div className="flex items-center gap-2 text-[11px] font-semibold text-slate-300">
      <span className="text-slate-500">{icon}</span>
      {title}
    </div>
  );
}

function ToggleRow({
  label,
  enabled,
  onToggle,
}: {
  label: string;
  enabled: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      className="flex w-full items-center justify-between rounded border border-[#252b32] bg-[#0d1014] px-3 py-2.5 text-left hover:border-[#3a424c]"
    >
      <span className="text-[11px] text-slate-300">{label}</span>
      <span
        className={`relative h-[15px] w-[27px] rounded-full transition ${
          enabled ? 'bg-cyan-800' : 'bg-slate-700'
        }`}
      >
        <span
          className={`absolute top-[2px] h-[11px] w-[11px] rounded-full bg-slate-100 transition ${
            enabled ? 'left-[14px]' : 'left-[2px]'
          }`}
        />
      </span>
    </button>
  );
}

function CrosshairIcon() {
  return <Crosshair size={13} />;
}

function WindIcon() {
  return <Wind size={13} />;
}

function Settings2Icon() {
  return <SlidersHorizontal size={13} />;
}
