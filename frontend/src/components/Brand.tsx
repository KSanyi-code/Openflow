import { Box } from 'lucide-react';

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <div className="flex h-8 w-8 items-center justify-center rounded border border-cyan-800/70 bg-cyan-950/40 text-cyan-300">
        <Box size={17} strokeWidth={1.7} />
      </div>
      {!compact && (
        <div>
          <div className="text-[13px] font-bold tracking-[0.18em] text-slate-100">
            OPENFLOW
          </div>
          <div className="mono mt-0.5 text-[9px] uppercase tracking-[0.12em] text-slate-500">
            CFD workbench
          </div>
        </div>
      )}
    </div>
  );
}
