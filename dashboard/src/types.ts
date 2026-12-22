export type GrowthNowcast =
  | { status: 'unavailable'; targetQuarter: string; reason: string }
  | { status: 'available'; nowcast: number; calibratedNowcast: number; structuralNowcast: number; measurementAdj: number; mlCalibrationAdj: number; targetQuarter: string; dataThrough: string; indicatorCount: number; indicatorMonths: Record<string,string>; series: string[] };

export interface PolicyReading {
  label?: string;
  bps?: number;
  actualRate: number;
  actualLabel: string;
  date: string;
  source: string;
  baseTaylorRate?: number;
  dataEnhancedTaylorRate?: number;
  enhancedBps?: number;
  capacity?: { source: string; referenceQuarter: string; published: string; shareOfFirms: number };
  reason?: string;
}
export interface PolicyStance { fed: PolicyReading; boc: PolicyReading; }
export interface BacktestMetric {
  windowStart: string; windowEnd: string; observations: number;
  baselineR2: number; calibratedR2: number; baselineRmse: number; calibratedRmse: number; rmseGain: number;
}
export interface DashboardData {
  asOf: string;
  generatedAt: string;
  liveSnapshot: { usGrowth: GrowthNowcast; canadaGrowth: GrowthNowcast; policyStance: PolicyStance };
  backtest: { us: BacktestMetric; canada: BacktestMetric };
}
