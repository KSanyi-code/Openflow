import type {
  BoundaryConditionMap,
  CreateProjectInput,
  DomainCenter,
  DomainDimensions,
  FlowRegime,
  GeometryUploadResult,
  MeshResolutionPreset,
  ModelTransform,
  ParaViewLaunchResult,
  Project,
  SolverJob,
  SystemStatus,
  TimeMode,
} from '../types';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api';
const REQUEST_TIMEOUT_MS = 10_000;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData =
    typeof FormData !== 'undefined' && init?.body instanceof FormData;
  const response = await fetch(`${API_BASE_URL.replace(/\/+$/, '')}${path}`, {
    ...init,
    headers: {
      ...(init?.body && !isFormData
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...init?.headers,
    },
    signal: init?.signal ?? AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });

  if (!response.ok) {
    const details = await response.text();
    throw new Error(
      details || `Request failed with status ${response.status}`,
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  const origin = API_BASE_URL.startsWith('http')
    ? new URL(API_BASE_URL).origin
    : window.location.origin;
  return new URL(path, origin).toString();
}

export const projectsApi = {
  systemStatus: () => request<SystemStatus>('/system/status'),
  list: () => request<Project[]>('/projects'),
  get: (id: string) => request<Project>(`/projects/${encodeURIComponent(id)}`),
  create: (input: CreateProjectInput) =>
    request<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify(input),
    }),
  update: (
    id: string,
    input: {
      domain: DomainDimensions;
      domainCenter: DomainCenter;
      modelTransform: ModelTransform;
      meshUrl: string;
      boundaryConditions: BoundaryConditionMap;
      kinematicViscosity: number;
      flowRegime: FlowRegime;
      temperatureK: number;
      referenceArea?: number | null;
      referenceLength?: number | null;
      iterations: number;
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
    },
  ) =>
    request<Project>(`/projects/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    }),
  remove: (id: string) =>
    request<void>(`/projects/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  uploadGeometry: (id: string, file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return request<GeometryUploadResult>(
      `/projects/${encodeURIComponent(id)}/geometry`,
      {
        method: 'POST',
        body: formData,
      },
    );
  },
  startSolver: (id: string) =>
    request<SolverJob>(`/projects/${encodeURIComponent(id)}/run`, {
      method: 'POST',
    }),
  openInParaView: (id: string) =>
    request<ParaViewLaunchResult>(
      `/projects/${encodeURIComponent(id)}/open-paraview`,
      { method: 'POST' },
    ),
};
