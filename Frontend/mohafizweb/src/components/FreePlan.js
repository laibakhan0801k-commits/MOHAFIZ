// The AI's own free-hand plan. Every number here comes from the flood model.
const TOOL_NAMES = { desilt: 'Desilt', widenChannel: 'Widen' };

export default function FreePlan({ plan, T, onAdd, added }) {
  if (!plan) return null;
  var keys = plan.places.map(function (p, i) { return 'free_' + i + '_' + p.location.lon.toFixed(6); });
  var done = keys.every(function (k) { return added[k]; });
  return (
    <div style={{ marginTop: 10, padding: 10, borderRadius: 11, border: '2px solid ' + T.flow, background: T.ink, color: T.mint, fontSize: 10.5, lineHeight: 1.5 }}>
      <div style={{ fontSize: 12, fontWeight: 800, color: T.paper }}>🚀 AI free-hand plan (major works)</div>
      <div style={{ fontSize: 20, fontWeight: 900, color: T.flow }}>{plan.saved_percent}% of flooded area saved</div>
      <div>Flooded: {plan.flooded_km2_before} → {plan.flooded_km2_after} km²</div>
      <div>Buildings: {plan.buildings_before} → {plan.buildings_after} · Roads: {plan.roads_before} → {plan.roads_after}</div>
      <div style={{ marginTop: 6 }}>
        {plan.works.map(function (w, i) {
          return (
            <div key={i}>
              <b style={{ color: T.paper }}>{TOOL_NAMES[w.tool] || w.tool} {w.nullah}</b>: {w.km} km, {w.tool === 'desilt' ? w.size + ' m silt removed' : 'to ' + w.size + ' m wide'}
            </div>
          );
        })}
      </div>
      <div style={{ fontSize: 9.5, opacity: 0.7, marginTop: 6 }}>
        Best of {plan.rounds_tried.length} tries ({plan.rounds_tried.join('% → ')}%).
        {plan.blocked_sections > 0 ? ' ' + plan.blocked_sections + ' section(s) left out by land checks.' : ''}
        {' '}These are large works; cost is not calculated and channel sizes are assumed.
      </div>
      <button
        disabled={done}
        onClick={function () { plan.places.forEach(function (p, i) { if (!added[keys[i]]) onAdd(p, keys[i]); }); }}
        style={{ marginTop: 6, width: '100%', padding: '7px', borderRadius: 8, border: 'none', background: done ? T.line : T.flow, color: done ? T.mint : T.ink, fontSize: 11, fontWeight: 800, cursor: done ? 'default' : 'pointer' }}
      >
        {done ? '✓ Added to plan' : 'Add to plan'}
      </button>
    </div>
  );
}
