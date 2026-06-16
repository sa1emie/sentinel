// Live data loader. Fetches /api/dashboard and exposes the same globals the
// original mockup used. Provides window.SENTINEL_READY (Promise) and
// window.SENTINEL_API for actions + reload.

(function () {
  const API = '/api/dashboard';

  async function load() {
    const resp = await fetch(API, { cache: 'no-store' });
    if (!resp.ok) throw new Error(`dashboard fetch failed: ${resp.status}`);
    const d = await resp.json();
    Object.assign(window, {
      TZ_LABEL: d.tz,
      NOW_MINUTES: d.now_minutes,
      TODAY_DATE_LOCAL: d.today_date_local,
      TODAY_LABEL: d.today_label,
      ASSIGNMENTS: d.assignments,
      PRAYERS: d.prayers,
      STUDY_BLOCKS: d.study_blocks,
      TODAY_EVENTS: d.today_events,
      EXAMS: d.exams,
      REMINDERS: d.reminders,
      SYS: d.sys,
      TIMELINE: d.timeline,
      DASHBOARD: d,
    });
    window.dispatchEvent(new CustomEvent('sentinel:reloaded', { detail: d }));
    return d;
  }

  window.SENTINEL_API = {
    base: '/api',
    reload: load,
    ack: (id) => fetch(`/api/ack/${id}`, { method: 'POST' }).then(r => r.json()),
    completeAssignment: (id) => fetch(`/api/assignments/${id}/complete`, { method: 'POST' }).then(r => r.json()),
    uncompleteAssignment: (id) => fetch(`/api/assignments/${id}/uncomplete`, { method: 'POST' }).then(r => r.json()),
    markPrayed: (id, prayed) =>
      fetch(`/api/prayers/${id}/prayed?prayed=${prayed ? 'true' : 'false'}`, { method: 'POST' }).then(r => r.json()),
    studyDone: (id) => fetch(`/api/study/${id}/done`, { method: 'POST' }).then(r => r.json()),
    studySkip: (id) => fetch(`/api/study/${id}/skip`, { method: 'POST' }).then(r => r.json()),
    studyReset: (id) => fetch(`/api/study/${id}/reset`, { method: 'POST' }).then(r => r.json()),
    forceSync: () => fetch('/api/sync/canvas', { method: 'POST' }).then(r => r.json()),
  };

  window.SENTINEL_READY = load().catch((e) => {
    console.error(e);
    document.getElementById('root').innerHTML =
      `<div style="padding:24px;color:#ff3b3b;font-family:monospace">
         Failed to load dashboard data: ${e.message}<br>
         Is the FastAPI app running and is the database initialized?
       </div>`;
    throw e;
  });
})();
