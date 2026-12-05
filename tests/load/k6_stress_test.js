// Grafana k6 staged ramp 50 -> 500 -> 1000 VUs against the Graph RAG API.
//   k6 run -e BASE_URL=http://localhost:8000 --summary-export tests/load/results/k6_summary.json tests/load/k6_stress_test.js
// Thresholds mirror the spec: P95 < 2500 ms, error rate < 1%. Cache-hit P95 < 400 ms is tracked separately.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Counter, Rate } from 'k6/metrics';
import { SharedArray } from 'k6/data';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const queries = new SharedArray('q', () => JSON.parse(open('./queries.json')));
const hitLatency = new Trend('latency_cache_hit', true);
const missLatency = new Trend('latency_cache_miss', true);
const degraded = new Counter('sre_degraded_or_open_responses');
const blocked = new Rate('guard_blocked');

export const options = {
  stages: [
    { duration: '30s', target: 50 },     // warm
    { duration: '45s', target: 500 },    // ramp
    { duration: '60s', target: 1000 },   // spike
    { duration: '30s', target: 1000 },   // hold
    { duration: '30s', target: 0 },      // recover
  ],
  thresholds: {
    http_req_duration: ['p(95)<2500'],
    http_req_failed: ['rate<0.01'],
    latency_cache_hit: ['p(95)<400'],
  },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

export default function () {
  // 30% of traffic hits the first 16 "popular" questions (semantic-cache friendly), the rest is unique multi-hop
  const q = Math.random() < 0.3 ? queries[Math.floor(Math.random() * 16)] : queries[Math.floor(Math.random() * queries.length)];
  const res = http.post(`${BASE}/query`, JSON.stringify({ query: q.q, tenant_id: q.tenant }),
    { headers: { 'Content-Type': 'application/json' }, timeout: '30s' });
  const ok = check(res, { 'status 200': (r) => r.status === 200, 'has answer': (r) => r.status === 200 && r.json('answer') !== undefined });
  if (ok) {
    const j = res.json();
    (j.cache_hit ? hitLatency : missLatency).add(res.timings.duration);
    if (j.sre_mode && j.sre_mode !== 'normal') degraded.add(1);
    blocked.add(j.blocked === true);
  }
  sleep(0.2 + Math.random() * 0.6);
}

export function teardown() {
  const s = http.get(`${BASE}/sre`).json();
  console.log(`SRE events during run: ${s.events.map((e) => e.kind).join(', ')}`);
}
