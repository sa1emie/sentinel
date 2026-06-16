// ---------- Reusable atoms ----------

const COLORS = {
  red:    { fg: '#ff3b3b', bg: 'rgba(255,59,59,0.10)',  border: 'rgba(255,59,59,0.35)',  label: 'RED' },
  amber:  { fg: '#ffb020', bg: 'rgba(255,176,32,0.08)', border: 'rgba(255,176,32,0.30)', label: 'AMB' },
  purple: { fg: '#a78bfa', bg: 'rgba(167,139,250,0.10)',border: 'rgba(167,139,250,0.30)',label: 'PRP' },
  cyan:   { fg: '#22d3ee', bg: 'rgba(34,211,238,0.08)', border: 'rgba(34,211,238,0.30)', label: 'CYN' },
  green:  { fg: '#4ade80', bg: 'rgba(74,222,128,0.10)', border: 'rgba(74,222,128,0.30)', label: 'GRN' },
};

const Panel = ({ title, meta, kbd, children, style, contentStyle }) => (
  <section
    style={{
      background: 'var(--bg-elev)',
      border: '1px solid var(--border)',
      display: 'flex',
      flexDirection: 'column',
      minHeight: 0,
      ...style,
    }}
  >
    <header
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '6px 10px',
        borderBottom: '1px solid var(--border)',
        background: 'var(--bg-elev-2)',
        flexShrink: 0,
        whiteSpace: 'nowrap',
        overflow: 'hidden',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, minWidth: 0, flex: 1, overflow: 'hidden' }}>
        <span style={{ color: 'var(--text-2)', flexShrink: 0 }}>┌─</span>
        <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'var(--text-0)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {title}
        </span>
        {meta && <span style={{ fontSize: 10, color: 'var(--text-3)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flexShrink: 1 }}>{meta}</span>}
      </div>
      {kbd && (
        <span style={{ fontSize: 10, color: 'var(--text-3)', border: '1px solid var(--border-bright)', padding: '0 5px', flexShrink: 0, marginLeft: 8 }}>
          {kbd}
        </span>
      )}
    </header>
    <div style={{ flex: 1, minHeight: 0, ...contentStyle }} className="scroll-thin">
      {children}
    </div>
  </section>
);

const StatusBadge = ({ children, color = 'var(--text-2)', bg = 'transparent' }) => (
  <span
    style={{
      fontSize: 9,
      fontWeight: 700,
      letterSpacing: '0.1em',
      color,
      background: bg,
      border: `1px solid ${color}`,
      padding: '1px 5px',
      lineHeight: 1.4,
    }}
  >
    {children}
  </span>
);

const Dot = ({ color }) => (
  <span style={{
    display: 'inline-block', width: 8, height: 8, background: color, flexShrink: 0,
  }} />
);

// ---------- Top header ----------

const ACCENT_VAR = { cyan: 'var(--cyan)', amber: 'var(--amber)', purple: 'var(--purple)', green: 'var(--green)' };

function TodayHeader({ now, showSeconds = true, showWeather = true, accent = 'cyan', stats }) {
  const dateStr = window.TODAY_LABEL.toUpperCase();
  const hh = ((now.getHours() + 11) % 12) + 1;
  const ampm = now.getHours() >= 12 ? 'PM' : 'AM';
  const tStr = showSeconds
    ? `${String(hh).padStart(2,'0')}:${String(now.getMinutes()).padStart(2,'0')}:${String(now.getSeconds()).padStart(2,'0')} ${ampm}`
    : `${String(hh).padStart(2,'0')}:${String(now.getMinutes()).padStart(2,'0')} ${ampm}`;
  const accentColor = ACCENT_VAR[accent] || ACCENT_VAR.cyan;

  const dueColor = stats.overdueCount > 0 ? 'var(--red)' : stats.totalDueToday > 0 ? 'var(--amber)' : 'var(--text-3)';

  return (
    <div style={{
      display: 'grid',
      gridTemplateColumns: 'minmax(360px, auto) 1fr auto',
      gap: 20,
      alignItems: 'center',
      padding: '10px 16px',
      borderBottom: '1px solid var(--border)',
      background: 'var(--bg-elev)',
      whiteSpace: 'nowrap',
    }}>
      {/* LEFT: brand + date + clock */}
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, whiteSpace: 'nowrap', minWidth: 0 }}>
        <span style={{ fontSize: 11, color: 'var(--text-3)', letterSpacing: '0.18em', fontWeight: 700 }}>SENTINEL</span>
        <span style={{ color: 'var(--text-4)' }}>//</span>
        <span style={{ fontSize: 17, fontWeight: 700, letterSpacing: '0.04em' }}>{dateStr}</span>
        <span style={{ fontSize: 17, color: 'var(--text-4)' }}>·</span>
        <span style={{ fontSize: 17, fontWeight: 500, color: accentColor, fontVariantNumeric: 'tabular-nums' }}>
          {tStr}<span className="blink" style={{ color: accentColor }}>_</span>
        </span>
        <span style={{ fontSize: 9, color: 'var(--text-3)', marginLeft: 2 }}>CDT</span>
      </div>

      {/* CENTER: 3-line summary */}
      <div style={{
        display: 'grid',
        gridTemplateRows: 'auto auto auto',
        rowGap: 1,
        paddingLeft: 16,
        borderLeft: '1px dashed var(--border-bright)',
        fontSize: 11,
        color: 'var(--text-1)',
        whiteSpace: 'nowrap',
        overflow: 'hidden',
      }}>
        <div style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
          <span style={{ color: 'var(--text-3)' }}>&gt; </span>
          <span style={{ color: dueColor, fontWeight: 700 }}>{stats.totalDueToday} items due today</span>
          {stats.overdueCount > 0 && (
            <span style={{ color: 'var(--red)', marginLeft: 6 }}>· {stats.overdueCount} OVERDUE</span>
          )}
        </div>
        <div style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
          <span style={{ color: 'var(--text-3)' }}>&gt; </span>
          {stats.missedPrayer ? (
            <span style={{ color: 'var(--amber)', fontWeight: 700 }}>
              {stats.missedPrayer.name[0].toUpperCase() + stats.missedPrayer.name.slice(1)} missed — mark prayed
            </span>
          ) : stats.nextPrayer ? (
            <span style={{ color: 'var(--green)' }}>
              <span style={{ fontWeight: 700 }}>{stats.nextPrayer.name[0].toUpperCase() + stats.nextPrayer.name.slice(1)}</span> in {stats.cd}
            </span>
          ) : (
            <span style={{ color: 'var(--text-3)' }}>all prayers done</span>
          )}
        </div>
        <div style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
          <span style={{ color: 'var(--text-3)' }}>&gt; </span>
          <span style={{ color: 'var(--purple)' }}>
            <span style={{ fontWeight: 700 }}>{stats.nextExamTitle}</span> in {stats.nextExamDays} days
          </span>
        </div>
      </div>

      {/* RIGHT: weather + status */}
      {showWeather && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexShrink: 0 }}>
          <span style={{ fontSize: 10, color: 'var(--text-3)' }}>74°F · CLEAR</span>
          <span style={{ color: 'var(--text-4)' }}>│</span>
          <span style={{ fontSize: 10, color: 'var(--green)' }}>● ONLINE</span>
          <span style={{ color: 'var(--text-4)' }}>│</span>
          <span style={{ fontSize: 10, color: 'var(--text-2)' }}>v0.4.2</span>
        </div>
      )}
      {!showWeather && <span />}
    </div>
  );
}

// ---------- Today timeline (vertical hour strip) ----------

function TodayTimeline({ nowMinutes, prayers, onTogglePrayer, density = 'regular' }) {
  const HOURS_START = 6;   // 6am
  const HOURS_END = 24;    // midnight
  const HOURS = HOURS_END - HOURS_START;
  const PX_PER_HOUR = density === 'compact' ? 24 : density === 'comfy' ? 38 : 30;
  const totalH = HOURS * PX_PER_HOUR;

  const minToY = (m) => ((m / 60) - HOURS_START) * PX_PER_HOUR;

  const rawItems = window.TIMELINE.filter(it => it.minute >= HOURS_START * 60 && it.minute < HOURS_END * 60);

  // Real collision detection: assign each item to a lane (0 or 1) such that
  // it doesn't visually overlap a prior item still occupying that lane.
  const items = (() => {
    const sorted = [...rawItems].sort((a, b) => a.minute - b.minute);
    const laneEnd = [0, 0]; // last end-minute placed in each lane
    return sorted.map(it => {
      // Visual height for collision = at least 25min worth of pixels
      const visualEnd = Math.max(it.end_minute, it.minute + 26);
      let lane = 0;
      if (laneEnd[0] > it.minute && laneEnd[1] <= it.minute) lane = 1;
      else if (laneEnd[0] > it.minute && laneEnd[1] > it.minute) {
        lane = laneEnd[0] <= laneEnd[1] ? 0 : 1;
      }
      laneEnd[lane] = Math.max(laneEnd[lane], visualEnd);
      return { ...it, _lane: lane };
    });
  })();

  return (
    <div style={{ display: 'flex', height: '100%', minHeight: 0 }}>
      {/* Hour gutter */}
      <div style={{
        width: 56, flexShrink: 0,
        borderRight: '1px solid var(--border)',
        background: 'var(--bg-elev-2)',
        position: 'relative',
        overflow: 'hidden',
      }}>
        <div style={{ position: 'relative', height: totalH, paddingTop: 4 }}>
          {Array.from({ length: HOURS + 1 }).map((_, i) => {
            const h = HOURS_START + i;
            if (h >= 24) return null; // suppress trailing midnight label
            const hh = ((h + 11) % 12) + 1;
            const ampm = h >= 12 && h < 24 ? 'pm' : 'am';
            return (
              <div key={i} style={{
                position: 'absolute',
                top: i * PX_PER_HOUR,
                left: 0, right: 0,
                fontSize: 10,
                color: 'var(--text-3)',
                paddingLeft: 8,
                fontVariantNumeric: 'tabular-nums',
                lineHeight: 1,
              }}>
                {hh < 10 ? ' ' + hh : hh}<span style={{ color: 'var(--text-4)' }}>{ampm}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Track */}
      <div className="scroll-thin" style={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
        <div style={{ position: 'relative', height: totalH, padding: '4px 8px', overflow: 'hidden' }}>
          {/* hour gridlines */}
          {Array.from({ length: HOURS + 1 }).map((_, i) => (
            <div key={i} style={{
              position: 'absolute',
              top: i * PX_PER_HOUR + 4,
              left: 0, right: 0,
              borderTop: i % 1 === 0 ? '1px dotted var(--border)' : 'none',
              opacity: 0.6,
            }} />
          ))}

          {/* current-time line */}
          {nowMinutes >= HOURS_START * 60 && nowMinutes < HOURS_END * 60 && (
            <div style={{
              position: 'absolute',
              top: minToY(nowMinutes) + 4,
              left: -4, right: 0,
              borderTop: '1px solid var(--red)',
              zIndex: 4,
              pointerEvents: 'none',
            }}>
              <span style={{
                position: 'absolute',
                left: -4, top: -7,
                width: 7, height: 7,
                background: 'var(--red)',
                borderRadius: 0,
              }} />
              <span style={{
                position: 'absolute',
                right: 0, top: -14,
                fontSize: 9, color: 'var(--red)',
                background: 'var(--bg)',
                padding: '0 4px',
                fontWeight: 700,
                letterSpacing: '0.1em',
              }}>
                NOW · {String(Math.floor(nowMinutes/60)).padStart(2,'0')}:{String(nowMinutes%60).padStart(2,'0')}
              </span>
            </div>
          )}

          {/* items */}
          {items.map((it, idx) => {
            const c = COLORS[it.color_token] || COLORS.cyan;
            const past = it.end_minute <= nowMinutes;
            const isCurrent = it.minute <= nowMinutes && it.end_minute > nowMinutes;
            const top = minToY(it.minute) + 4;
            const dur = (it.end_minute - it.minute) / 60;
            const rawH = it.kind === 'event' || it.kind === 'study'
              ? Math.max(18, dur * PX_PER_HOUR - 2)
              : 22;
            // clamp so blocks never bleed past the visible window
            const blockH = Math.max(14, Math.min(rawH, totalH - top - 4));
            const lane = it._lane;
            const isThin = it.kind === 'prayer' || it.kind === 'due';

            const titleText = it.kind === 'prayer'
              ? `${(it.name||'').toUpperCase()} · ${it.at_local || ''}`
              : it.kind === 'due'
                ? `${it.course_code} DUE · ${it.title}`
                : `${it.course_code} · ${it.title}${it.location ? ' @ ' + it.location : ''} · ${it.start_at_local || ''}`;

            return (
              <div key={`${it.kind}-${it.id}`} title={titleText} style={{
                position: 'absolute',
                top,
                left: lane === 0 ? 4 : '50%',
                width: lane === 0 ? 'calc(50% - 8px)' : 'calc(50% - 4px)',
                height: blockH,
                background: c.bg,
                border: `1px solid ${c.border}`,
                borderLeft: `3px solid ${c.fg}`,
                padding: '2px 6px',
                opacity: past ? 0.35 : 1,
                display: 'flex',
                flexDirection: 'column',
                justifyContent: isThin ? 'center' : 'flex-start',
                overflow: 'hidden',
                zIndex: isCurrent ? 3 : 2,
                boxShadow: isCurrent ? `inset 0 0 0 1px ${c.fg}` : 'none',
              }}>
                <div style={{
                  display: 'flex', alignItems: 'center', gap: 6,
                  fontSize: 10, color: c.fg, fontWeight: 600,
                  letterSpacing: '0.05em',
                }}>
                  <span style={{ fontVariantNumeric: 'tabular-nums', color: c.fg }}>
                    {it.kind === 'due' ? '↳ DUE' : (it.start_at_local || it.at_local || '').toUpperCase()}
                  </span>
                  {it.kind === 'prayer' && (
                    <span
                      onClick={() => onTogglePrayer(it.id)}
                      style={{
                        cursor: 'pointer',
                        marginLeft: 'auto',
                        fontSize: 10,
                        border: `1px solid ${it.prayed ? 'var(--green)' : 'var(--text-3)'}`,
                        color: it.prayed ? 'var(--green)' : 'var(--text-2)',
                        padding: '0 4px',
                        userSelect: 'none',
                        lineHeight: 1.4,
                      }}
                      title="toggle prayed"
                    >
                      {it.prayed ? '[x] PRAYED' : '[ ] MARK'}
                    </span>
                  )}
                  {it.kind === 'study' && (
                    <span style={{ marginLeft: 'auto', fontSize: 9, color: it.status === 'done' ? 'var(--green)' : 'var(--text-2)' }}>
                      {it.status === 'done' ? '[x] DONE' : '[ ] PLAN'}
                    </span>
                  )}
                </div>
                <div style={{
                  fontSize: 11, color: 'var(--text-0)',
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                  marginTop: 1,
                }}>
                  {it.kind === 'prayer'
                    ? <span style={{ textTransform: 'capitalize', fontWeight: 600 }}>{it.name}</span>
                    : it.kind === 'due'
                      ? <><span style={{ color: c.fg, fontWeight: 700 }}>{it.course_code}</span> {it.title}</>
                      : <><span style={{ color: c.fg, fontWeight: 700 }}>{it.course_code}</span> {it.title}</>
                  }
                </div>
                {!isThin && it.location && blockH > 36 && (
                  <div style={{ fontSize: 9, color: 'var(--text-3)', marginTop: 1 }}>@ {it.location}</div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

// ---------- Prayer panel ----------

function fmtCountdown(secs) {
  if (secs <= 0) return 'NOW';
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = secs % 60;
  if (h > 0) return `${h}h${String(m).padStart(2,'0')}m`;
  return `${m}m${String(s).padStart(2,'0')}s`;
}

function PrayerPanel({ prayers, nowMinutes, nowSec, onToggle, missedStyle = 'amber-pulse' }) {
  const nextIdx = prayers.findIndex(p => p.minute > nowMinutes);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {prayers.map((p, i) => {
        const isNext = i === nextIdx;
        const past = p.minute <= nowMinutes;
        const missed = past && !p.prayed; // accountability cue
        const secsUntil = isNext ? Math.max(0, (p.minute - nowMinutes) * 60 - nowSec) : 0;

        // Decide row treatment
        const usePulseAmber = missed && missedStyle === 'amber-pulse';
        const useFlatAmber = missed && missedStyle === 'amber';
        const useDim = missed && missedStyle === 'dim';

        const accent = usePulseAmber || useFlatAmber
          ? 'var(--amber)'
          : isNext ? 'var(--green)'
          : useDim ? 'var(--text-3)'
          : past ? 'var(--text-3)' : 'var(--text-1)';

        const bg = usePulseAmber || useFlatAmber ? 'rgba(255,176,32,0.06)'
          : isNext ? 'rgba(74,222,128,0.05)'
          : 'transparent';

        const borderColor = usePulseAmber || useFlatAmber ? 'var(--amber)'
          : isNext ? 'var(--green)'
          : 'transparent';

        const className = usePulseAmber ? 'pulse-amber' : isNext ? 'pulse-green' : '';

        return (
          <div
            key={p.id}
            className={className}
            style={{
              display: 'grid',
              gridTemplateColumns: '60px 1fr 90px 28px',
              gap: 8,
              alignItems: 'center',
              padding: '8px 10px',
              borderBottom: i < prayers.length - 1 ? '1px solid var(--border)' : 'none',
              background: bg,
              border: `1px solid ${borderColor}`,
              opacity: useDim ? 0.55 : 1,
              flex: 1,
              minHeight: 0,
            }}
          >
            <span style={{
              fontSize: 11, fontWeight: 700, letterSpacing: '0.1em',
              textTransform: 'uppercase',
              color: accent,
            }}>
              {p.name}
            </span>
            <span style={{
              fontSize: 14, fontVariantNumeric: 'tabular-nums',
              color: missed && !useDim ? 'var(--text-0)' : isNext ? 'var(--text-0)' : past ? 'var(--text-3)' : 'var(--text-1)',
              fontWeight: 500,
              whiteSpace: 'nowrap',
            }}>
              {p.at_local}
            </span>
            <span style={{
              fontSize: 10, fontVariantNumeric: 'tabular-nums',
              color: missed && !useDim ? 'var(--amber)' : isNext ? 'var(--green)' : 'var(--text-3)',
              fontWeight: 700, textAlign: 'right',
              letterSpacing: '0.05em',
              whiteSpace: 'nowrap',
            }}>
              {missed && !useDim ? 'DID YOU PRAY?' : isNext ? `IN ${fmtCountdown(secsUntil)}` : past && p.prayed ? 'PRAYED' : ''}
            </span>
            <button
              onClick={() => onToggle(p.id)}
              style={{
                width: 22, height: 22,
                background: missed && !useDim ? 'rgba(255,176,32,0.1)' : 'transparent',
                border: `1px solid ${p.prayed ? 'var(--green)' : missed && !useDim ? 'var(--amber)' : 'var(--text-3)'}`,
                color: p.prayed ? 'var(--green)' : missed && !useDim ? 'var(--amber)' : 'var(--text-3)',
                cursor: 'pointer',
                fontSize: 13,
                fontFamily: 'inherit',
                lineHeight: 1,
                padding: 0,
              }}
              title={p.prayed ? 'unmark' : 'mark prayed'}
            >
              {p.prayed ? '✓' : missed && !useDim ? '!' : '–'}
            </button>
          </div>
        );
      })}
    </div>
  );
}

// ---------- Deadlines ----------

function Deadlines({ assignments, ackedIds, onAck, compact = false }) {
  const padY = compact ? 4 : 6;
  // Group by day_offset
  const groups = {};
  assignments.forEach(a => {
    if (!groups[a.day_offset]) groups[a.day_offset] = [];
    groups[a.day_offset].push(a);
  });
  const dayLabels = ['TODAY', 'TOMORROW', 'MON 04/27', 'TUE 04/28', 'WED 04/29', 'THU 04/30', 'FRI 05/01'];
  // Wait — day_offset 0 is Sat, so:
  const labelFor = (off) => {
    const labels = ['SAT · TODAY', 'SUN · TOMORROW', 'MON 04/27', 'TUE 04/28', 'WED 04/29', 'THU 04/30', 'FRI 05/01'];
    return labels[off] || `+${off}d`;
  };

  return (
    <div>
      {Object.keys(groups).sort((a, b) => +a - +b).map(off => (
        <div key={off}>
          <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '5px 10px',
            background: 'var(--bg-elev-2)',
            borderTop: '1px solid var(--border)',
            borderBottom: '1px solid var(--border)',
            fontSize: 10,
            color: 'var(--text-2)',
            letterSpacing: '0.1em',
            fontWeight: 700,
          }}>
            <span style={{ color: 'var(--text-3)' }}>──</span>
            <span>{labelFor(+off)}</span>
            <span style={{ marginLeft: 'auto', color: 'var(--text-3)' }}>
              {groups[off].length} ITEM{groups[off].length > 1 ? 'S' : ''}
            </span>
          </div>
          {groups[off].map(a => {
            const c = COLORS[a.color_token];
            const acked = ackedIds.includes(a.id);
            return (
              <div key={a.id} style={{
                display: 'grid',
                gridTemplateColumns: '6px 64px 1fr 92px 52px',
                columnGap: 6,
                alignItems: 'center',
                padding: `${padY}px 10px`,
                borderBottom: '1px solid var(--border)',
                opacity: acked ? 0.4 : 1,
                fontSize: 11,
                minWidth: 0,
              }}>
                <Dot color={c.fg} />
                <span style={{ color: c.fg, fontWeight: 700, fontSize: 10, letterSpacing: '0.02em', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {a.course_code}
                </span>
                <span style={{
                  color: 'var(--text-0)',
                  whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                  textDecoration: acked ? 'line-through' : 'none',
                  minWidth: 0,
                }}>
                  {a.title}
                </span>
                <span style={{ color: 'var(--text-2)', fontSize: 10, fontVariantNumeric: 'tabular-nums', textAlign: 'right', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {a.due_at_local}<span style={{ color: 'var(--text-3)' }}> · {a.points_possible}p</span>
                </span>
                <div style={{ textAlign: 'right' }}>
                {a.overdue && !acked ? (
                  <StatusBadge color="var(--red)" bg="rgba(255,59,59,0.1)">OVRD</StatusBadge>
                ) : (
                  <button
                    onClick={() => onAck(a.id)}
                    style={{
                      fontSize: 9, fontFamily: 'inherit', fontWeight: 700,
                      background: 'transparent',
                      border: `1px solid ${acked ? 'var(--green)' : 'var(--text-3)'}`,
                      color: acked ? 'var(--green)' : 'var(--text-2)',
                      padding: '2px 6px',
                      cursor: 'pointer',
                      letterSpacing: '0.1em',
                    }}
                  >
                    {acked ? 'ACKED' : 'ACK'}
                  </button>
                )}
                </div>
              </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

// ---------- Exams ----------

function ExamsPanel({ exams }) {
  return (
    <div>
      {exams.map((e, i) => {
        const c = COLORS.purple;
        const urgent = e.days_until <= 7;
        return (
          <div key={e.id} style={{
            display: 'grid',
            gridTemplateColumns: '52px 1fr',
            columnGap: 10,
            alignItems: 'center',
            padding: '7px 10px',
            borderBottom: i < exams.length - 1 ? '1px solid var(--border)' : 'none',
            borderLeft: `2px solid ${urgent ? 'var(--purple)' : 'var(--purple-dim)'}`,
            background: urgent ? 'rgba(167,139,250,0.04)' : 'transparent',
            minWidth: 0,
          }}>
            <div style={{
              width: 52,
              textAlign: 'center',
              padding: '2px 0',
              border: `1px solid ${urgent ? c.fg : c.border}`,
              background: urgent ? c.bg : 'transparent',
              flexShrink: 0,
              boxSizing: 'border-box',
            }}>
              <div style={{ fontSize: 15, fontWeight: 700, color: urgent ? c.fg : 'var(--text-1)', lineHeight: 1, fontVariantNumeric: 'tabular-nums' }}>
                {e.days_until}
              </div>
              <div style={{ fontSize: 8, color: 'var(--text-3)', letterSpacing: '0.1em' }}>DAYS</div>
            </div>
            <div style={{ minWidth: 0, overflow: 'hidden' }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'baseline', whiteSpace: 'nowrap', overflow: 'hidden' }}>
                <span style={{ color: c.fg, fontSize: 10, fontWeight: 700, flexShrink: 0 }}>{e.course_code}</span>
                <span style={{ fontSize: 9, color: 'var(--text-3)', letterSpacing: '0.08em', flexShrink: 0 }}>
                  · {e.event_type.toUpperCase()}
                </span>
              </div>
              <div style={{
                fontSize: 11, color: 'var(--text-0)',
                whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
              }}>
                {e.title}
              </div>
              <div style={{ fontSize: 9, color: 'var(--text-3)', marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {e.start_at_local} · {e.location}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ---------- Study blocks ----------

function StudyPanel({ blocks, doneIds, skippedIds, onToggle, onSkip }) {
  const today = blocks.filter(b => b.day_offset === 0);
  const tom = blocks.filter(b => b.day_offset === 1);

  const Section = ({ label, items }) => (
    <div>
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: 6,
        padding: '5px 10px',
        background: 'var(--bg-elev-2)',
        borderTop: '1px solid var(--border)',
        borderBottom: '1px solid var(--border)',
        fontSize: 10,
        color: 'var(--text-2)',
        letterSpacing: '0.1em',
        fontWeight: 700,
        whiteSpace: 'nowrap',
      }}>
        <span style={{ color: 'var(--text-3)' }}>──</span>
        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>{label}</span>
        <span style={{ color: 'var(--text-3)', flexShrink: 0 }}>{items.length}b · {items.reduce((s, b) => s + b.minutes, 0)}m</span>
      </div>
      {items.map(b => {
        const c = COLORS.cyan;
        const done = doneIds.includes(b.id) || b.status === 'done';
        const skipped = skippedIds.includes(b.id);
        return (
          <div key={b.id} style={{
            padding: '7px 10px',
            borderBottom: '1px solid var(--border)',
            opacity: skipped ? 0.4 : 1,
            display: 'grid',
            gridTemplateColumns: '1fr 60px 60px',
            gap: 6,
            alignItems: 'center',
          }}>
            <div style={{ minWidth: 0 }}>
              <div style={{
                display: 'flex', gap: 6, alignItems: 'baseline',
                fontSize: 11, fontVariantNumeric: 'tabular-nums',
                whiteSpace: 'nowrap', overflow: 'hidden',
              }}>
                <span style={{ color: c.fg, fontWeight: 700, whiteSpace: 'nowrap' }}>{b.start_at_local}—{b.end_at_local}</span>
                <span style={{ color: 'var(--text-3)', flexShrink: 0 }}>{b.minutes}m</span>
              </div>
              <div style={{ fontSize: 10, color: 'var(--text-2)', marginTop: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                <span style={{ color: 'var(--text-3)' }}>for: </span><span style={{ color: 'var(--text-0)' }}>{b.title.replace(/^Study:\s*/, '')}</span>
                <span style={{ color: 'var(--text-3)' }}> · {b.course_code}</span>
              </div>
            </div>
            <button
              onClick={() => onToggle(b.id)}
              disabled={skipped}
              style={{
                fontSize: 9, fontFamily: 'inherit', fontWeight: 700,
                background: 'transparent',
                border: `1px solid ${done ? 'var(--green)' : 'var(--text-3)'}`,
                color: done ? 'var(--green)' : 'var(--text-1)',
                padding: '2px 4px',
                cursor: skipped ? 'not-allowed' : 'pointer',
                letterSpacing: '0.05em',
                whiteSpace: 'nowrap',
              }}
            >
              {done ? '[x] DONE' : '[ ] DONE'}
            </button>
            <button
              onClick={() => onSkip(b.id)}
              style={{
                fontSize: 9, fontFamily: 'inherit', fontWeight: 700,
                background: 'transparent',
                border: `1px solid ${skipped ? 'var(--red)' : 'var(--text-3)'}`,
                color: skipped ? 'var(--red)' : 'var(--text-3)',
                padding: '2px 4px',
                cursor: 'pointer',
                letterSpacing: '0.05em',
                whiteSpace: 'nowrap',
              }}
            >
              {skipped ? 'SKIP✓' : 'SKIP'}
            </button>
          </div>
        );
      })}
    </div>
  );

  return (
    <div>
      <Section label="TODAY · SAT" items={today} />
      <Section label="TOMORROW · SUN" items={tom} />
    </div>
  );
}

// ---------- Side rail ----------

function SideRail({ onPing }) {
  const Row = ({ label, value, valColor = 'var(--text-0)', warn }) => (
    <div style={{
      display: 'grid',
      gridTemplateColumns: '1fr auto',
      gap: 6,
      alignItems: 'baseline',
      padding: '5px 10px',
      borderBottom: '1px solid var(--border)',
      fontSize: 9,
      whiteSpace: 'nowrap',
    }}>
      <span style={{ color: 'var(--text-3)', letterSpacing: '0.04em', overflow: 'hidden', textOverflow: 'ellipsis' }}>{label}</span>
      <span style={{
        color: warn ? 'var(--red)' : valColor,
        fontWeight: warn ? 700 : 500,
        fontVariantNumeric: 'tabular-nums',
        fontSize: 10,
        textAlign: 'right',
      }}>
        {value}
      </span>
    </div>
  );

  const sys = window.SYS;
  return (
    <div style={{
      width: 220,
      background: 'var(--bg-elev)',
      borderLeft: '1px solid var(--border)',
      display: 'flex',
      flexDirection: 'column',
      flexShrink: 0,
      minHeight: 0,
      overflow: 'hidden',
    }}>
      <div style={{
        padding: '8px 10px',
        borderBottom: '1px solid var(--border)',
        background: 'var(--bg-elev-2)',
        fontSize: 10,
        fontWeight: 700,
        letterSpacing: '0.1em',
        color: 'var(--text-1)',
      }}>
        ── SYS
      </div>

      <Row label="REMINDERS" value={`${sys.reminders_pending} PEND`} valColor="var(--amber)" />
      <Row label="CANVAS" value={`${sys.canvas_last_sync}`} />
      <Row label="· age" value={`${sys.canvas_age_min}m ago`} valColor="var(--text-2)" />
      <Row label="PRAYER CACHE" value={`${sys.prayer_cache_age_h}h ago`} />
      <Row label="PARSE CONFLICT" value={sys.parse_log_conflicts} warn={sys.parse_log_conflicts > 0} />
      <Row label="UPTIME" value={sys.uptime} valColor="var(--green)" />

      <div style={{
        padding: '6px 10px',
        borderBottom: '1px solid var(--border)',
        background: 'var(--bg-elev-2)',
        fontSize: 10,
        fontWeight: 700,
        letterSpacing: '0.1em',
        color: 'var(--text-1)',
        marginTop: 4,
      }}>
        ── PENDING
      </div>
      <div className="scroll-thin" style={{ flex: 1, overflowY: 'auto', minHeight: 0 }}>
      {window.REMINDERS.map(r => (
        <div key={r.id} style={{
          padding: '6px 10px',
          borderBottom: '1px solid var(--border)',
          fontSize: 10,
        }}>
          <div style={{ display: 'flex', gap: 5, alignItems: 'center', marginBottom: 2, whiteSpace: 'nowrap' }}>
            <span style={{
              fontSize: 8,
              fontWeight: 700,
              color: r.tier === 1 ? 'var(--cyan)' : r.tier === 2 ? 'var(--amber)' : 'var(--red)',
              border: `1px solid currentColor`,
              padding: '0 3px',
              letterSpacing: '0.08em',
              flexShrink: 0,
            }}>T{r.tier}</span>
            <span style={{ color: 'var(--text-3)', fontSize: 9, flexShrink: 0 }}>#{r.ack_code}</span>
            <span style={{ color: r.sent ? 'var(--green)' : 'var(--text-3)', marginLeft: 'auto', fontSize: 8, flexShrink: 0, letterSpacing: '0.05em' }}>
              {r.sent ? '● SENT' : '○ QUEUE'}
            </span>
          </div>
          <div style={{ color: 'var(--text-1)', fontSize: 10, lineHeight: 1.3, overflow: 'hidden', textOverflow: 'ellipsis', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }}>
            {r.message}
          </div>
        </div>
      ))}
      </div>

      <div style={{ padding: '8px 10px', borderTop: '1px solid var(--border)', background: 'var(--bg-elev-2)', flexShrink: 0 }}>
        <button
          onClick={onPing}
          style={{
            width: '100%',
            background: 'transparent',
            border: '1px solid var(--cyan)',
            color: 'var(--cyan)',
            fontFamily: 'inherit',
            fontSize: 10,
            fontWeight: 700,
            padding: '5px 0',
            letterSpacing: '0.12em',
            cursor: 'pointer',
          }}
        >
          [⟳] FORCE SYNC
        </button>
        <div style={{ fontSize: 9, color: 'var(--text-3)', marginTop: 5, textAlign: 'center' }}>
          press <kbd style={{ border: '1px solid var(--border-bright)', padding: '0 3px' }}>R</kbd> to refresh
        </div>
      </div>
    </div>
  );
}

Object.assign(window, {
  COLORS, Panel, StatusBadge, Dot,
  TodayHeader, TodayTimeline, PrayerPanel, Deadlines, ExamsPanel, StudyPanel, SideRail,
  fmtCountdown,
});
