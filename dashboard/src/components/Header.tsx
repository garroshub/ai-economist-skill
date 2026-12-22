import { Terminal } from 'lucide-react';

export default function Header({ asOf }: { asOf: string }) {
  return <header className="terminal-header py-4 px-6 mb-6">
    <div className="flex flex-wrap items-center justify-between gap-3 max-w-7xl mx-auto">
      <div className="flex items-center gap-3">
        <div className="bg-bloomberg-emerald p-1.5 rounded-sm"><Terminal size={24} className="text-black" /></div>
        <div><h1 className="text-xl font-bold text-bloomberg-emerald tracking-tight">ECONOMICS ML INTELLIGENCE HUB</h1>
          <p className="text-xs text-bloomberg-teal uppercase tracking-widest">US and Canada GDP nowcasts &amp; policy diagnostics</p></div>
      </div>
      <div className="text-[11px] text-bloomberg-teal uppercase tracking-widest">Snapshot as of <time className="text-white font-bold" dateTime={asOf}>{asOf}</time></div>
    </div>
  </header>;
}
