const { useState, useEffect, useRef } = React;

const TWEAK_DEFAULTS = /*EDITMODE-BEGIN*/{
  "missedPrayerStyle": "amber-pulse",
  "showSeconds": true,
  "showWeather": true,
  "compactDeadlines": false,
  "timelineDensity": "regular",
  "accent": "cyan"
}/*EDITMODE-END*/;

function App() {
  const [t, setTweak] = window.useTweaks(TWEAK_DEFAULTS);

  // Live "now" — driven by the user's actual local clock. We re-render every
  // second so countdowns and the timeline NOW marker stay accurate.
  const [, setTick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setTick(tt => tt + 1), 1000);
    return () => clearInterval(id);
  }, []);
  // Refetch the dashboard bundle every 60s so server-side state (new acks,
  // dispatched reminders, mark-prayed from SMS) propagates without manual reload.
  useEffect(() => {
    const id = setInterval(() => {
      window.SENTINEL_API && window.SENTINEL_API.reload().catch(() => {});
    }, 60_000);
    return () => clearInterval(id);
  }, []);
  const now = new Date();
  const nowSec = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds();
  const nowMinutes = Math.floor(nowSec / 60);

  // Prayer state — Asr (id 18) is past 14:42 in our data. Default to NOT prayed
  // so we can demo the missed-prayer amber state when the user toggles "all
  // prayed" off.
  const [prayerStates, setPrayerStates] = useState(() => {
    const s = {};
    window.PRAYERS.forEach(p => { s[p.id] = p.prayed; });
    return s;
  });
  const togglePrayer = (id) => {
    setPrayerStates(s => {
      const next = !s[id];
      if (window.SENTINEL_API) window.SENTINEL_API.markPrayed(id, next).catch(console.error);
      return { ...s, [id]: next };
    });
  };
  const livePrayers = window.PRAYERS.map(p => ({ ...p, prayed: prayerStates[p.id] }));

  // Acks: server-driven via reminder ack endpoint. We track local "just acked"
  // for instant UI feedback; the next 60s refetch will reconcile.
  // Completed-assignment IDs. The dashboard payload filters out completed
  // assignments so this starts empty after a fresh fetch; the local state is
  // just for instant UI feedback between click and the next 60s refetch.
  const [acked, setAcked] = useState([]);
  // Deadline ACK button: marks the assignment completed (server-side also
  // dismisses any pending reminders for it). `acked` here mirrors the assignment-id
  // state expected by the Deadlines panel for instant UI feedback.
  const ackOne = (assignmentId) => {
    setAcked(a => a.includes(assignmentId) ? a.filter(x => x !== assignmentId) : [...a, assignmentId]);
    if (window.SENTINEL_API) {
      const isAcked = acked.includes(assignmentId);
      (isAcked
        ? window.SENTINEL_API.uncompleteAssignment(assignmentId)
        : window.SENTINEL_API.completeAssignment(assignmentId)
      ).catch(console.error);
    }
  };

  const initStudyDone = (window.STUDY_BLOCKS || []).filter(b => b.status === 'done').map(b => b.id);
  const initStudySkipped = (window.STUDY_BLOCKS || []).filter(b => b.status === 'skipped').map(b => b.id);
  const [studyDone, setStudyDone] = useState(initStudyDone);
  const [studySkipped, setStudySkipped] = useState(initStudySkipped);
  const toggleStudy = (id) => {
    setStudyDone(s => {
      const has = s.includes(id);
      if (window.SENTINEL_API) {
        (has ? window.SENTINEL_API.studyReset(id) : window.SENTINEL_API.studyDone(id)).catch(console.error);
      }
      return has ? s.filter(x => x !== id) : [...s, id];
    });
  };
  const skipStudy = (id) => {
    setStudySkipped(s => {
      const has = s.includes(id);
      if (window.SENTINEL_API) {
        (has ? window.SENTINEL_API.studyReset(id) : window.SENTINEL_API.studySkip(id)).catch(console.error);
      }
      return has ? s.filter(x => x !== id) : [...s, id];
    });
  };

  // Stats for summary
  const overdueCount = window.ASSIGNMENTS.filter(a => a.overdue && !acked.includes(a.id)).length;
  const dueTodayCount = window.ASSIGNMENTS.filter(a => a.day_offset === 0 && !a.overdue && !acked.includes(a.id)).length;
  const totalDueToday = overdueCount + dueTodayCount;
  const nextPrayer = livePrayers.find(p => p.minute > nowMinutes && !p.prayed);
  const missedPrayer = livePrayers.find(p => p.minute <= nowMinutes && !p.prayed);
  const nextExam = (window.EXAMS && window.EXAMS[0]) || null;
  const nextExamDays = nextExam ? nextExam.days_until : null;

  let cd = '';
  if (nextPrayer) {
    const secsUntil = (nextPrayer.minute - nowMinutes) * 60 - (nowSec % 60);
    cd = window.fmtCountdown(secsUntil);
  }

  return (
    <div style={{
      width: '100vw', height: '100vh',
      display: 'flex', flexDirection: 'column', overflow: 'hidden',
    }}>
      <window.TodayHeader
        now={now}
        showSeconds={t.showSeconds}
        showWeather={t.showWeather}
        accent={t.accent}
        stats={{
          totalDueToday, overdueCount,
          nextPrayer, missedPrayer, cd,
          nextExamTitle: nextExam ? nextExam.title : null,
          nextExamDays,
        }}
      />

      <div style={{ display: 'flex', flex: 1, minHeight: 0 }}>
        <div style={{
          flex: 1,
          display: 'grid',
          gridTemplateColumns: '340px 1fr 1.05fr',
          gridTemplateRows: '1fr 1fr',
          gap: 1,
          background: 'var(--border)',
          minHeight: 0,
        }}>
          <div style={{ gridRow: '1 / span 2', background: 'var(--bg-elev)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <window.Panel title="Timeline · Today" meta="06→00" kbd="T" style={{ flex: 1, border: 'none' }} contentStyle={{ overflow: 'hidden' }}>
              <window.TodayTimeline
                nowMinutes={nowMinutes}
                prayers={livePrayers}
                onTogglePrayer={togglePrayer}
                density={t.timelineDensity}
              />
            </window.Panel>
          </div>

          <div style={{ background: 'var(--bg-elev)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <window.Panel
              title="Salah · Today"
              meta={missedPrayer ? `MISSED: ${missedPrayer.name}` : nextPrayer ? `next: ${nextPrayer.name}` : 'all done'}
              kbd="P"
              style={{ flex: 1, border: 'none' }}
            >
              <window.PrayerPanel
                prayers={livePrayers}
                nowMinutes={nowMinutes}
                nowSec={nowSec % 60}
                onToggle={togglePrayer}
                missedStyle={t.missedPrayerStyle}
              />
            </window.Panel>
          </div>

          <div style={{ background: 'var(--bg-elev)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <window.Panel title="Exams · 30d" meta={`${window.EXAMS.length} scheduled`} kbd="X" style={{ flex: 1, border: 'none' }} contentStyle={{ overflowY: 'auto' }}>
              <window.ExamsPanel exams={window.EXAMS} />
            </window.Panel>
          </div>

          <div style={{ background: 'var(--bg-elev)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <window.Panel title="Deadlines · 7d" meta={`${window.ASSIGNMENTS.length - acked.length} open`} kbd="D" style={{ flex: 1, border: 'none' }} contentStyle={{ overflowY: 'auto' }}>
              <window.Deadlines assignments={window.ASSIGNMENTS} ackedIds={acked} onAck={ackOne} compact={t.compactDeadlines} />
            </window.Panel>
          </div>

          <div style={{ background: 'var(--bg-elev)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <window.Panel title="Study · Today + Tomorrow" meta={`${studyDone.length}/${window.STUDY_BLOCKS.length} done`} kbd="S" style={{ flex: 1, border: 'none' }} contentStyle={{ overflowY: 'auto' }}>
              <window.StudyPanel blocks={window.STUDY_BLOCKS} doneIds={studyDone} skippedIds={studySkipped} onToggle={toggleStudy} onSkip={skipStudy} />
            </window.Panel>
          </div>
        </div>

        <window.SideRail onPing={() => {
          if (!window.SENTINEL_API) return;
          window.SENTINEL_API.forceSync()
            .then(() => window.SENTINEL_API.reload())
            .catch(console.error);
        }} />
      </div>

      {/* Bottom status bar — single line, compressed */}
      <div style={{
        height: 22, flexShrink: 0,
        background: 'var(--bg-elev-2)',
        borderTop: '1px solid var(--border)',
        display: 'flex', alignItems: 'center',
        padding: '0 12px', gap: 12,
        fontSize: 10, color: 'var(--text-3)',
        letterSpacing: '0.05em',
        whiteSpace: 'nowrap', overflow: 'hidden',
      }}>
        <span style={{ color: 'var(--green)', flexShrink: 0 }}>● READY</span>
        <span style={{ flexShrink: 0 }}>│</span>
        <span style={{ flexShrink: 0 }}>EMT: <span style={{ color: 'var(--amber)' }}>6:00pm lab</span></span>
        <span style={{ flexShrink: 0 }}>│</span>
        <span style={{ flexShrink: 0 }}>QIBLA <span style={{ color: 'var(--text-1)' }}>23.4° NE</span></span>
        <span style={{ flexShrink: 0 }}>│</span>
        <span style={{ flexShrink: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>FOCUS <span style={{ color: 'var(--cyan)' }}>BIOL 3315 · Midterm 1</span></span>
        <span style={{ marginLeft: 'auto', flexShrink: 0 }}>[Q] quit · [/] cmd · [?] help</span>
      </div>

      <window.TweaksPanel title="Tweaks">
        <window.TweakSection label="Prayer panel" />
        <window.TweakRadio
          label="Missed prayer cue"
          value={t.missedPrayerStyle}
          options={['amber-pulse', 'amber', 'dim']}
          onChange={(v) => setTweak('missedPrayerStyle', v)}
        />
        <window.TweakSection label="Header" />
        <window.TweakToggle label="Show seconds in clock" value={t.showSeconds} onChange={(v) => setTweak('showSeconds', v)} />
        <window.TweakToggle label="Show weather + status" value={t.showWeather} onChange={(v) => setTweak('showWeather', v)} />
        <window.TweakRadio
          label="Accent color"
          value={t.accent}
          options={['cyan', 'amber', 'purple', 'green']}
          onChange={(v) => setTweak('accent', v)}
        />
        <window.TweakSection label="Layout" />
        <window.TweakRadio
          label="Timeline density"
          value={t.timelineDensity}
          options={['compact', 'regular', 'comfy']}
          onChange={(v) => setTweak('timelineDensity', v)}
        />
        <window.TweakToggle label="Compact deadlines" value={t.compactDeadlines} onChange={(v) => setTweak('compactDeadlines', v)} />
      </window.TweaksPanel>
    </div>
  );
}

(window.SENTINEL_READY || Promise.resolve()).then(() => {
  ReactDOM.createRoot(document.getElementById('root')).render(<App />);
});
