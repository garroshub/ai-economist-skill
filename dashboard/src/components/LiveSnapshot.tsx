import { Activity, BarChart3, TrendingUp } from 'lucide-react';
import type { GrowthNowcast, PolicyStance } from '../types';

function Row({ label, value }: { label: string; value: string }) {
  return <div className="flex justify-between gap-2 text-xs"><span className="text-bloomberg-teal">{label}</span><span>{value}</span></div>;
}
const percent = (v?: number) => v === undefined ? 'Not available' : v.toFixed(2) + '%';
const pp = (v: number) => (v >= 0 ? '+' : '') + v.toFixed(2) + ' pp';

function GrowthCard({ country, g }: { country: 'US'|'Canada'; g: GrowthNowcast }) {
  return <section className={'bento-card border-l-4 ' + (country === 'US' ? 'border-l-bloomberg-emerald' : 'border-l-bloomberg-teal')}>
    <div className="flex items-center justify-between text-bloomberg-teal"><h2 className="text-xs uppercase font-bold">{country} GDP · {g.targetQuarter}</h2>{country==='US'?<TrendingUp size={16}/>:<Activity size={16}/>}</div>
    {g.status==='unavailable' ? <><p className="mt-4 mb-2 text-lg font-bold">Forecast unavailable</p><p className="text-sm text-bloomberg-teal">{g.reason}.</p></> :
      <><p className="mt-2 mb-3 text-xs text-bloomberg-teal">Real GDP · QoQ, not annualized</p>
        <div className="grid grid-cols-2 gap-3 mb-4">
          <div><span className="text-xs text-bloomberg-teal">Structural</span><div className="text-2xl font-bold">{percent(g.structuralNowcast)}</div></div>
          <div><span className="text-xs text-bloomberg-teal">Calibrated</span><div className="text-2xl font-bold text-bloomberg-emerald">{percent(g.calibratedNowcast)}</div></div>
        </div><div className="space-y-1">
          {Object.entries(g.indicatorMonths).map(([name,month])=><Row key={name} label={name} value={month}/>)}<Row label="ML calibration" value={pp(g.mlCalibrationAdj)}/></div></>}
  </section>;
}

export default function LiveSnapshot({ usGrowth, canadaGrowth, policyStance }: { usGrowth: GrowthNowcast; canadaGrowth: GrowthNowcast; policyStance: PolicyStance }) {
  return <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
    <GrowthCard country="US" g={usGrowth}/><GrowthCard country="Canada" g={canadaGrowth}/>
    <section className="bento-card border-l-4 border-l-bloomberg-blue">
      <div className="flex justify-between text-bloomberg-teal"><h2 className="text-xs uppercase font-bold">Policy diagnostics</h2><BarChart3 size={16}/></div>
      {Object.entries(policyStance).map(([bank,v])=><div key={bank} className="mt-3 border-t border-bloomberg-lightGray pt-2">
        <div className="flex items-center justify-between"><b>{bank==='fed'?'Fed':'BoC'}</b><span className="text-xs">{v.label ? 'Base: ' + v.label : 'Observed rate only'}</span></div>
        <a href={v.source} className="text-xs text-bloomberg-teal underline">{v.actualLabel} · {v.date}</a>
        <Row label="Observed" value={percent(v.actualRate)}/><Row label="Base Taylor" value={percent(v.baseTaylorRate)}/>
        {v.dataEnhancedTaylorRate !== undefined
          ? <Row label="Enhanced Taylor" value={percent(v.dataEnhancedTaylorRate)}/>
          : v.reason && <p className="mt-1 text-xs text-bloomberg-teal">{v.reason}.</p>}
        {v.capacity && <p className="mt-1 text-xs text-bloomberg-teal">Capacity proxy: <a href={v.capacity.source} className="underline">BoC business survey</a> · {v.capacity.referenceQuarter}</p>}
        {v.capacity && <a className="mt-1 block text-xs text-bloomberg-teal underline" href="https://github.com/garroshub/ai-economist-skill/blob/main/scripts/README.md#canadian-taylor-diagnostics">Base Taylor was closer in 2024–25</a>}
      </div>)}
    </section>
  </div>;
}
