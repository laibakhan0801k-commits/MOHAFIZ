// Hover text for a nullah. Capacities are from the JICA flood study of the
// Lai Nullah basin (openjicareport.jica.go.jp/pdf/11734035_11.pdf): Table
// R B.6 (the three kas) and R B.7 (Lai Nullah). `flows` comes from the
// backend for the storm currently being simulated.
const CAPACITY = {
  'Bedarawali Kas': '730 m³/s (JICA survey, lower 2.2 km)',
  'Tenawali Kas': '320 m³/s (JICA survey, lower 2.2 km)',
  'Saidpur Kas': '200 m³/s (JICA survey, lower 3.5 km)',
  'Saidpur + Tenawali Kas': '520 m³/s (sum of the two surveys)',
};

// The backend passes one number around: a storm in mm (plus a blockage code),
// or, from 10,000,000 up, a river overflow in centimetres above the banks.
export const levelText = (wl) => (wl >= 1e7
  ? `${((wl % 100000) / 100).toFixed(2)} m over banks`
  : `${Math.round((wl % 1000) * 10) / 10} mm storm`);
export const buildingStormLimit = (wl) => (wl >= 1e7 ? 0 : wl % 1000);

// Table R B.7 (m3/s), placed by approximate bridge latitude. Same points as
// _LAI_LAT / _LAI_TODAY in Backend/channel_model.py, so the hover shows what
// the model uses at that spot.
const LAI_LAT = [33.590, 33.598, 33.608, 33.625, 33.635, 33.640, 33.645];
const LAI_CAPACITY = [620, 620, 800, 890, 880, 690, 640];
function laiCapacityAt(lat) {
  const last = LAI_LAT.length - 1;
  if (lat <= LAI_LAT[0]) return LAI_CAPACITY[0];
  if (lat >= LAI_LAT[last]) return LAI_CAPACITY[last];
  const i = LAI_LAT.findIndex((x) => x >= lat);
  const share = (lat - LAI_LAT[i - 1]) / (LAI_LAT[i] - LAI_LAT[i - 1]);
  return Math.round((LAI_CAPACITY[i - 1] + share * (LAI_CAPACITY[i] - LAI_CAPACITY[i - 1])) / 10) * 10;
}

// The app's text colour is light, and MapLibre popups are white.
const dark = (html) => `<div style="color:#0f172a">${html}</div>`;

export function nullahPopupHTML(props, flows, lat) {
  const name = props.nullah;
  const small = 'color:#64748b;font-size:11px;max-width:230px';
  if (!name) {
    return dark(`<strong>${props.name || 'Unnamed stream'}</strong><br/>Capacity: <b>not measured</b>
      <div style="${small}">No surveyed figure. JICA found these streams' banks generally adequate, so they flood only when Lai Nullah backs up into them.</div>`);
  }
  let now = `<div style="${small}">Run a simulation to see the flow in this nullah.</div>`;
  const f = flows && flows[name];
  if (f && f.over_banks_m !== undefined) {
    now = `<div style="margin-top:4px;color:#dc2626">Water now <b>${f.over_banks_m} m above the banks</b></div>`;
  } else if (f) {
    const full = Math.round((100 * f.flow) / f.capacity);
    const over = f.flow > f.capacity;
    now = `<div style="margin-top:4px;color:${over ? '#dc2626' : '#15803d'}">
      Flow now: <b>${f.flow} m³/s</b> (${full}% of ${f.capacity}${name === 'Lai Nullah' ? ', the tightest section' : ''})<br/>
      <b>${over ? 'OVERFLOWING' : 'Inside its banks'}</b>${f.blocked_percent
        ? `<br/>Capacity cut by ${f.blocked_percent}% (blocked)` : ''}</div>`;
  }
  const capacity = !CAPACITY[name] && name !== 'Lai Nullah'
    ? 'Capacity: <b>not measured</b> (model estimate)'
    : name === 'Lai Nullah'
    ? `Capacity here: <b>about ${laiCapacityAt(lat)} m³/s</b> (JICA, design after improvement)`
    : `Capacity: <b>${CAPACITY[name]}</b>`;
  return dark(`<strong>${name}</strong><br/>${capacity}${now}`);
}
