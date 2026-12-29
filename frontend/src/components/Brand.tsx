export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <img
        src="/openflow-logo.svg"
        alt="OpenFlow"
        className="h-8 w-8 shrink-0 rounded"
      />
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
