export const DOMAIN_FACES = [
  'minX',
  'maxX',
  'minY',
  'maxY',
  'minZ',
  'maxZ',
] as const;

export type DomainFace = (typeof DOMAIN_FACES)[number];
export type BoundaryConditionType =
  | 'velocity_inlet'
  | 'pressure_inlet'
  | 'outlet'
  | 'wall'
  | 'symmetry';
export type SolverStatus = 'ready' | 'running' | 'completed' | 'error';
export type SolverJobStatus = 'queued' | 'running' | 'completed' | 'failed';
export type FlowRegime = 'incompressible' | 'compressible';
export type TimeMode = 'steady' | 'transient';
export type MeshResolutionPreset =
  | 'coarse'
  | 'medium'
  | 'fine'
  | 'ultra'
  | 'custom';

export interface BoundaryCondition {
  type: BoundaryConditionType;
  velocityMagnitude: number;
  pressure: number | null;
}

export interface DomainDimensions {
  x: number;
  y: number;
  z: number;
}

export interface DomainCenter {
  x: number;
  y: number;
  z: number;
}

export interface ModelTransform {
  position: DomainCenter;
  rotation: DomainCenter;
  scale: DomainCenter;
}

export type BoundaryConditionMap = Partial<
  Record<DomainFace, BoundaryCondition>
>;

export interface AeroForces {
  cd: number;
  cl: number;
  cs: number;
  dragN: number;
  liftN: number;
  sideN: number;
  referenceArea: number;
  referenceLength: number;
}

export interface Project {
  id: string;
  name: string;
  path: string;
  updatedAt: string;
  status: SolverStatus;
  kinematicViscosity: number;
  flowRegime: FlowRegime;
  temperatureK: number;
  referenceArea?: number | null;
  referenceLength?: number | null;
  aeroForces?: AeroForces | null;
  iterations: number;
  endTime?: number;
  writeInterval: number;
  timeMode: TimeMode;
  transientEndTime: number;
  deltaT: number;
  maxCourant: number;
  writeIntervalSeconds: number;
  meshResolutionPreset: MeshResolutionPreset;
  baseCellSize: number;
  cellsX: number;
  cellsY: number;
  cellsZ: number;
  surfaceRefinementLevel: number;
  meshUrl?: string;
  domain?: DomainDimensions;
  domainCenter?: DomainCenter;
  modelTransform?: ModelTransform;
  boundaryConditions?: BoundaryConditionMap;
}

export interface SystemStatus {
  openfoamInstalled: boolean;
  paraviewInstalled: boolean;
  cpuCores: number;
}

export interface CreateProjectInput {
  name: string;
}

export interface GeometryUploadResult {
  filename: string;
  meshUrl: string;
}

export interface SolverJob {
  jobId: string;
  projectId: string;
  status: SolverJobStatus;
  eventsUrl: string;
}

export interface ParaViewLaunchResult {
  status: 'started';
  pid: number;
  caseFile: string;
}
