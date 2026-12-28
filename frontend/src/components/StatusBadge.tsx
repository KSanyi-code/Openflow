import { Circle, LoaderCircle } from 'lucide-react';
import type { SolverStatus } from '../types';

const statusLabel: Record<SolverStatus, string> = {
  ready: 'Ready',
  running: 'Running',
  completed: 'Completed',
  error: 'Error',
};

export function StatusBadge({ status }: { status: SolverStatus }) {
  const tone: Record<SolverStatus, string> = {
    ready: 'border-slate-700 bg-slate-800/60 text-slate-300',
    running: 'border-cyan-900 bg-cyan-950/50 text-cyan-300',
    completed: 'border-emerald-900 bg-emerald-950/50 text-emerald-300',
    error: 'border-rose-900 bg-rose-950/50 text-rose-300',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-1 text-[10px] font-semibold uppercase tracking-wider ${tone[status]}`}
    >
      {status === 'running' ? (
        <LoaderCircle size={12} className="animate-spin" />
      ) : (
        <Circle size={8} fill="currentColor" />
      )}
      {statusLabel[status]}
    </span>
  );
}
