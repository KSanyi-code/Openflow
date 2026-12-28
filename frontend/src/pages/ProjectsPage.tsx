import { useEffect, useState, type FormEvent } from 'react';
import {
  ArrowRight,
  Clock3,
  FolderOpen,
  FolderPlus,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { Brand } from '../components/Brand';
import { ErrorNotice } from '../components/ErrorNotice';
import { StatusBadge } from '../components/StatusBadge';
import { projectsApi } from '../services/api';
import type { Project, SystemStatus } from '../types';

function SystemStatusPill({
  label,
  installed,
  error,
  helpPath,
}: {
  label: string;
  installed: boolean | undefined;
  error: string | null;
  helpPath?: string;
}) {
  const state =
    installed === undefined
      ? error
        ? 'Unavailable'
        : 'Checking'
      : installed
        ? 'Available'
        : 'Missing';
  const dotClass =
    installed === undefined
      ? 'bg-slate-500'
      : installed
        ? 'bg-emerald-500'
        : 'bg-rose-500';
  const title =
    installed === false && helpPath
      ? `Install OpenFOAM 14 using ${helpPath}.`
      : error ?? `${label}: ${state}`;

  return (
    <span
      role="status"
      aria-label={`${label}: ${state}`}
      title={title}
      tabIndex={0}
      className="inline-flex h-7 items-center gap-2 rounded border border-[#2b3139] bg-[#11151a] px-2.5 text-[10px] text-slate-300"
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} />
      <span>{label}</span>
      <span className="text-slate-500">{state}</span>
    </span>
  );
}

interface ProjectsPageProps {
  projects: Project[];
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onCreate: (name: string) => Promise<void>;
  onOpen: (project: Project) => void;
  onDelete: (project: Project) => Promise<void>;
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Unknown'
    : date.toLocaleString(undefined, {
        month: 'short',
        day: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
}

export function ProjectsPage({
  projects,
  loading,
  error,
  onRefresh,
  onCreate,
  onOpen,
  onDelete,
}: ProjectsPageProps) {
  const [creating, setCreating] = useState(false);
  const [projectName, setProjectName] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [systemStatusError, setSystemStatusError] = useState<string | null>(null);

  useEffect(() => {
    let subscribed = true;
    projectsApi
      .systemStatus()
      .then((status) => {
        if (subscribed) setSystemStatus(status);
      })
      .catch((cause: unknown) => {
        if (!subscribed) return;
        setSystemStatusError(
          cause instanceof Error ? cause.message : 'System status request failed.',
        );
      });
    return () => {
      subscribed = false;
    };
  }, []);

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = projectName.trim();
    if (!name) return;

    setBusy(true);
    setActionError(null);
    try {
      await onCreate(name);
    } catch (cause) {
      setActionError(
        cause instanceof Error ? cause.message : 'Unable to create project.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(project: Project) {
    if (!window.confirm(`Delete "${project.name}"? This cannot be undone.`)) {
      return;
    }
    setBusy(true);
    setActionError(null);
    try {
      await onDelete(project);
    } catch (cause) {
      setActionError(
        cause instanceof Error ? cause.message : 'Unable to delete project.',
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="min-h-screen bg-[#090b0e] text-slate-200">
      <header className="flex min-h-[62px] flex-wrap items-center justify-between gap-3 border-b border-[#20252c] bg-[#0d1014] px-7 py-2">
        <Brand />
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="mono hidden text-[10px] uppercase tracking-[0.14em] text-slate-500 sm:block">
            Engineering environment
          </span>
          <SystemStatusPill
            label="OpenFOAM 14"
            installed={systemStatus?.openfoamInstalled}
            error={systemStatusError}
            helpPath="docs/SETUP_AND_TUTORIAL.md"
          />
          <SystemStatusPill
            label="ParaView"
            installed={systemStatus?.paraviewInstalled}
            error={systemStatusError}
          />
          <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
          <span className="text-[11px] text-slate-400">Local workspace</span>
        </div>
      </header>

      <section className="mx-auto max-w-[1260px] px-8 py-12">
        <div className="mb-9 flex flex-wrap items-end justify-between gap-5">
          <div>
            <div className="mono mb-2 text-[10px] uppercase tracking-[0.2em] text-cyan-500">
              Project management / 01
            </div>
            <h1 className="text-[30px] font-semibold tracking-tight text-slate-100">
              Simulation projects
            </h1>
            <p className="mt-2 text-sm text-slate-500">
              Manage CFD cases and continue your engineering workflow.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onRefresh}
              disabled={loading}
              className="inline-flex h-9 items-center gap-2 rounded border border-[#2b3139] bg-[#11151a] px-3 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
              Refresh
            </button>
            <button
              type="button"
              onClick={() => {
                setCreating(true);
                setActionError(null);
              }}
              className="inline-flex h-9 items-center gap-2 rounded border border-cyan-700 bg-cyan-700/90 px-3.5 text-xs font-semibold text-white transition hover:bg-cyan-600"
            >
              <Plus size={14} />
              New project
            </button>
          </div>
        </div>

        {(error || actionError) && (
          <div className="mb-5">
            <ErrorNotice
              message={actionError || error || ''}
              onDismiss={actionError ? () => setActionError(null) : undefined}
            />
          </div>
        )}

        {creating && (
          <form
            onSubmit={handleCreate}
            className="mb-6 flex flex-wrap items-end gap-3 rounded border border-[#303740] bg-[#101419] p-4"
          >
            <label className="min-w-[220px] flex-1">
              <span className="mb-1.5 block text-[11px] font-medium text-slate-400">
                Project name
              </span>
              <input
                autoFocus
                value={projectName}
                onChange={(event) => setProjectName(event.target.value)}
                placeholder="e.g. Wing profile study"
                maxLength={120}
                className="h-9 w-full rounded border border-[#343b45] bg-[#0b0e12] px-3 text-sm text-slate-100 outline-none placeholder:text-slate-600 focus:border-cyan-700"
              />
            </label>
            <button
              type="submit"
              disabled={busy || !projectName.trim()}
              className="h-9 rounded bg-cyan-700 px-4 text-xs font-semibold text-white hover:bg-cyan-600"
            >
              {busy ? 'Creating…' : 'Create case'}
            </button>
            <button
              type="button"
              onClick={() => setCreating(false)}
              className="h-9 rounded border border-[#343b45] px-3 text-xs text-slate-400 hover:text-white"
            >
              Cancel
            </button>
          </form>
        )}

        <div className="mb-3 flex items-center justify-between">
          <h2 className="mono text-[10px] font-medium uppercase tracking-[0.17em] text-slate-500">
            Case directory
          </h2>
          <span className="mono text-[10px] text-slate-600">
            {projects.length.toString().padStart(2, '0')} CASES
          </span>
        </div>

        {loading && projects.length === 0 ? (
          <div className="flex min-h-56 items-center justify-center rounded border border-[#20252c] bg-[#0d1014] text-sm text-slate-500">
            <RefreshCw size={15} className="mr-2 animate-spin" />
            Connecting to project service…
          </div>
        ) : projects.length === 0 ? (
          <div className="flex min-h-64 flex-col items-center justify-center rounded border border-dashed border-[#2b3139] bg-[#0d1014] px-6 text-center">
            <FolderOpen size={25} strokeWidth={1.4} className="mb-3 text-slate-600" />
            <div className="text-sm font-medium text-slate-300">
              {error ? 'Project service unavailable' : 'No projects yet'}
            </div>
            <p className="mt-1.5 max-w-sm text-xs leading-5 text-slate-500">
              {error
                ? 'Check that the backend is running and the API base URL is configured, then refresh.'
                : 'Create a project to start setting up a CFD simulation case.'}
            </p>
            {!error && (
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="mt-4 inline-flex items-center gap-2 text-xs font-medium text-cyan-400 hover:text-cyan-300"
              >
                <FolderPlus size={14} />
                Create your first project
              </button>
            )}
          </div>
        ) : (
          <div className="overflow-hidden rounded border border-[#242a31] bg-[#0d1014]">
            <div className="grid grid-cols-[minmax(220px,1.4fr)_minmax(180px,1fr)_150px_132px_80px] gap-3 border-b border-[#242a31] bg-[#11151a] px-5 py-2.5 text-[10px] font-medium uppercase tracking-wider text-slate-500">
              <span>Project</span>
              <span>Directory</span>
              <span>Last modified</span>
              <span>Solver status</span>
              <span />
            </div>
            {projects.map((project) => (
              <article
                key={project.id}
                className="grid grid-cols-[minmax(220px,1.4fr)_minmax(180px,1fr)_150px_132px_80px] items-center gap-3 border-b border-[#1c2127] px-5 py-4 last:border-b-0 hover:bg-[#12171c]"
              >
                <button
                  type="button"
                  onClick={() => onOpen(project)}
                  className="group flex min-w-0 items-center gap-3 text-left"
                >
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded border border-[#303741] bg-[#171c22] text-slate-400 group-hover:border-cyan-900 group-hover:text-cyan-300">
                    <FolderOpen size={16} />
                  </div>
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium text-slate-200 group-hover:text-white">
                      {project.name}
                    </span>
                    <span className="mono mt-1 block text-[10px] text-slate-600">
                      ID {project.id}
                    </span>
                  </span>
                </button>
                <span className="mono truncate text-[11px] text-slate-500" title={project.path}>
                  {project.path}
                </span>
                <span className="flex items-center gap-1.5 text-[11px] text-slate-500">
                  <Clock3 size={12} />
                  {formatDate(project.updatedAt)}
                </span>
                <span>
                  <StatusBadge status={project.status} />
                </span>
                <div className="flex items-center justify-end gap-1">
                  <button
                    type="button"
                    aria-label={`Open ${project.name}`}
                    onClick={() => onOpen(project)}
                    className="flex h-7 w-7 items-center justify-center rounded text-slate-500 hover:bg-[#252c34] hover:text-slate-100"
                  >
                    <ArrowRight size={14} />
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete ${project.name}`}
                    disabled={busy}
                    onClick={() => void handleDelete(project)}
                    className="flex h-7 w-7 items-center justify-center rounded text-slate-600 hover:bg-rose-950/50 hover:text-rose-300"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}

        <footer className="mt-6 flex items-center justify-between border-t border-[#1e242b] pt-4 text-[10px] text-slate-600">
          <span className="mono">OPENFLOW / PROJECT MANAGER</span>
          <span className="flex items-center gap-1.5">
            <MoreHorizontal size={13} />
            Project data is managed by the connected backend
          </span>
        </footer>
      </section>
    </main>
  );
}
