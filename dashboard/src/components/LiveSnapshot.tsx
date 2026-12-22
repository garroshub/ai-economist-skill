import { Activity, BarChart3, TrendingUp } from 'lucide-react';
import type { GrowthNowcast, PolicyStance } from '../types';

const percent = (value?: number) => value === undefined ? 'n/a' : value.toFixed(2) + '%';
const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const policyRows = [
  ['Observed', 'actualRate'],
  ['Base Taylor', 'baseTaylorRate'],
  ['Enhanced Taylor', 'dataEnhancedTaylorRate'],
] as const;

function coverage(g: Extract<GrowthNowcast, { status: 'available' }>) {
  const dates = Object.values(g.indicatorMonths ?? {}).filter(d => /^\d{4}-(0[1-9]|1[0-2])$/.test(d)).sort();
  const first = dates[0] ?? g.dataThrough;
  const last = dates[dates.length - 1] ?? g.dataThrough;
  const label = (date: string, withYear = true) => {
    const [year, month] = date.split('-');
    return months[Number(month) - 1] ? months[Number(month) - 1] + (withYear ? ' ' + year : '') : date;
  };
  if (first === last) return label(last);
  return label(first, first.slice(0, 4) !== last.slice(0, 4)) + '–' + label(last);
}

function GrowthCard({ country, g }: { country: 'US' | 'Canada'; g: GrowthNowcast }) {
  return <section className={'bento-card border-l-4 ' + (country === 'US' ? 'border-l-bloomberg-emerald' : 'border-l-bloomberg-teal')}>
    <div className="flex items-center justify-between gap-2 text-bloomberg-teal">
      <h2 className="text-xs uppercase font-bold">{country} GDP · {g.targetQuarter}</h2>
      {country === 'US' ? <TrendingUp size={16} /> : <Activity size={16} />}
    </div>
    {g.status === 'unavailable' ? <p className="mt-4 text-sm text-bloomberg-teal">Forecast unavailable</p> :
      <>
        <p className="mt-2 mb-3 text-xs text-bloomberg-teal">Real GDP · QoQ, not annualized</p>
        <div className="grid grid-cols-2 gap-3">
          <div><span className="text-xs text-bloomberg-teal">Structural</span><div className="text-xl font-bold">{percent(g.structuralNowcast)}</div></div>
          <div><span className="text-xs text-bloomberg-teal">Calibrated</span><div className="text-xl font-bold text-bloomberg-emerald">{percent(g.calibratedNowcast)}</div></div>
        </div>
        <p className="mt-3 text-[11px] text-bloomberg-teal">Data: {coverage(g)}</p>
      </>}
  </section>;
}

export default function LiveSnapshot({ usGrowth, canadaGrowth, policyStance }: { usGrowth: GrowthNowcast; canadaGrowth: GrowthNowcast; policyStance: PolicyStance }) {
  const quarter = policyStance.boc.capacity?.referenceQuarter.replace(/^(\d{4})(Q[1-4])$/, '$2 $1');
  return <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
    <GrowthCard country="US" g={usGrowth} /><GrowthCard country="Canada" g={canadaGrowth} />
    <section className="bento-card border-l-4 border-l-bloomberg-blue">
      <div className="flex items-center justify-between gap-2 text-bloomberg-teal">
        <h2 className="text-xs uppercase font-bold">Policy rates</h2><BarChart3 size={16} />
      </div>
      <table className="mt-2 w-full text-xs tabular-nums">
        <caption className="sr-only">Observed and Taylor rule rates in percent</caption>
        <thead><tr><td /><th scope="col" className="pb-1 text-right text-bloomberg-teal">Fed</th><th scope="col" className="pb-1 text-right text-bloomberg-teal">BoC</th></tr></thead>
        <tbody>
          {policyRows.map(([label, key]) => <tr key={key}>
            <th scope="row" className="py-1 pr-2 text-left font-normal">{label}</th>
            <td className="pl-2 text-right font-bold">{percent(policyStance.fed[key])}</td>
            <td className="pl-2 text-right font-bold">{percent(policyStance.boc[key])}</td>
          </tr>)}
        </tbody>
      </table>
      {quarter && <p className="mt-2 text-[11px] text-bloomberg-teal">BoC survey · {quarter}</p>}
    </section>
  </div>;
}
