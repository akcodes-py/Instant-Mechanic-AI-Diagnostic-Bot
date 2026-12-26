import { useEffect, useRef, useState } from 'react';
import { CONTACT, HistoryData, Job, api, Diagnosis } from '../api';

interface Msg { role: 'user' | 'assistant'; content: string; ai?: boolean; escalation?: boolean; unsafe?: boolean }

const URGENCY_STYLE: Record<string, string> = {
  low: 'bg-emerald-400/15 text-emerald-300 border-emerald-400/40',
  medium: 'bg-amber-400/15 text-amber-300 border-amber-400/40',
  high: 'bg-orange-400/15 text-orange-300 border-orange-400/40',
  critical: 'bg-red-500/15 text-red-300 border-red-500/50',
};

const JOB_SKILLS = ['battery_jumpstart', 'flat_tyre', 'towing', 'fuel_delivery', 'key_lockout', 'general_repair', 'inspection'];
const TERMINAL_JOB = ['ACCEPTED', 'NO_MECHANIC_FOUND', 'CANCELLED', 'COMPLETED'];
const DEMO_POS = { lat: 28.4595, lng: 77.0266 }; // Sector 75, Gurugram (demo)

function getQuickReplies(text: string): string[] {
  const t = text.toLowerCase();
  if (!t.includes('?')) return [];
  if ((t.includes('soft') || t.includes('spongy')) && t.includes('abs')) {
    return ['Soft pedal', 'Vibration', 'ABS light', 'All of these'];
  }
  if (t.includes('rapid clicking') || t.includes('complete silence')) {
    return ['Rapid clicking', 'Single click', 'Complete silence', 'Lights are off'];
  }
  if (t.includes('steam') || t.includes('red zone')) {
    return ['Steam from bonnet', 'Gauge in red', 'Coolant smell', 'All of these'];
  }
  if (t.includes('completely flat') || t.includes('spare tyre')) {
    return ['Completely flat', 'Slow leak', 'Have a spare', 'No spare'];
  }
  if (t.includes('at idle') && t.includes('turning')) {
    return ['At idle', 'Accelerating', 'Braking', 'Turning'];
  }
  return [];
}

function getPosition(): Promise<{ lat: number; lng: number; demo: boolean }> {
  return new Promise((resolve) => {
    if (!navigator.geolocation) { resolve({ ...DEMO_POS, demo: true }); return; }
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude, demo: false }),
      () => resolve({ ...DEMO_POS, demo: true }),
      { timeout: 5000, maximumAge: 60000 },
    );
  });
}

function jobStatusText(job: Job): string {
  if (job.status === 'ACCEPTED') return 'A mechanic accepted your job. They will contact you shortly · call us if you do not hear within a few minutes.';
  if (job.status === 'NO_MECHANIC_FOUND') return 'No nearby mechanic with this skill is online right now. Call us and we will arrange help.';
  if (job.status === 'OFFERED') return `Waiting for a nearby mechanic to accept… (${job.candidates} candidate${job.candidates === 1 ? '' : 's'} in reach)`;
  return 'Finding nearby mechanics…';
}

function Urgency({ level }: { level: string }) {
  return (
    <span aria-label={`Urgency: ${level}`} className={`inline-block rounded-full border px-3 py-1 text-xs font-extrabold uppercase tracking-wide ${URGENCY_STYLE[level] || URGENCY_STYLE.medium}`}>
      {level}
    </span>
  );
}

export default function Chatbot({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [session, setSession] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [vehicle, setVehicle] = useState({ vehicle_make: '', vehicle_model: '', vehicle_year: '' });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [diag, setDiag] = useState<Diagnosis | null>(null);
  const [diagLoading, setDiagLoading] = useState(false);
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [showBooking, setShowBooking] = useState(false);
  const [booking, setBooking] = useState({ name: '', phone: '', service_type: 'general_repair', location: '', vehicle_details: '', notes: '', scheduled_at: '' });
  const [bookingDone, setBookingDone] = useState<string>('');
  const [bookingId, setBookingId] = useState<string>('');
  const [job, setJob] = useState<Job | null>(null);
  const [jobBusy, setJobBusy] = useState(false);
  const [jobDemoPos, setJobDemoPos] = useState(false);
  const [lookupId, setLookupId] = useState('');
  const [showLookup, setShowLookup] = useState(false);
  const [editingVehicle, setEditingVehicle] = useState(true);
  const boxRef = useRef<HTMLDivElement>(null);

  const hasVehicle = Boolean(
    vehicle.vehicle_make.trim() || vehicle.vehicle_model.trim() || vehicle.vehicle_year.trim(),
  );
  const vehicleSummary = [vehicle.vehicle_year.trim(), vehicle.vehicle_make.trim(), vehicle.vehicle_model.trim()]
    .filter(Boolean)
    .join(' ');

  useEffect(() => {
    if (open) {
      try {
        const s = localStorage.getItem('im-session');
        if (s) {
          setSession(s);
          api.history(s).then((h: HistoryData) => {
            setMsgs(h.messages.map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content })));
            if (h.diagnoses[0]) setDiag(h.diagnoses[0]);
          }).catch(() => {});
        }
        const jid = localStorage.getItem('im-job');
        if (jid) api.job(jid).then(setJob).catch(() => { try { localStorage.removeItem('im-job'); } catch { /* noop */ } });
      } catch { /* private mode */ }
    }
  }, [open ]);

  useEffect(() => { boxRef.current?.scrollTo({ top: boxRef.current.scrollHeight, behavior: 'smooth' }); }, [msgs, loading]);

  // Phase 3 driver polling: refresh the job until a terminal status.
  useEffect(() => {
    if (!open || !job?.job_id || TERMINAL_JOB.includes(job.status)) return;
    let stopped = false;
    const timer = setInterval(() => {
      api.job(job.job_id).then((j) => { if (!stopped) setJob(j); }).catch(() => { /* keep polling */ });
    }, 3000);
    return () => { stopped = true; clearInterval(timer); };
  }, [open, job?.job_id, job?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!open) return null;

  async function send(text?: string) {
    const message = (text ?? input).trim();
    if (!message || loading) return;
    setError(''); setSuccess('');
    setMsgs((m) => [...m, { role: 'user', content: message }]);
    setInput('');
    if (hasVehicle) setEditingVehicle(false);
    setLoading(true);
    try {
      const r = await api.chat(session, message, vehicle);
      setSession(r.session_id);
      try { localStorage.setItem('im-session', r.session_id); } catch { /* noop */ }
      setMsgs((m) => [
        ...m,
        {
          role: 'assistant',
          content: r.reply,
          ai: r.ai_used,
          escalation: Boolean(r.escalation || r.unsafe || r.action === 'ready'),
          unsafe: Boolean(r.unsafe),
        },
      ]);
      if (r.action === 'ready') setSuccess('I have enough detail · book a mechanic below or tap “Get diagnosis”.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong. Call +91 6392077642 for urgent help.');
    } finally { setLoading(false); }
  }

  async function getDiagnosis() {
    if (!session) { setError('Chat first so I know your symptoms, then request a diagnosis.'); return; }
    setDiagLoading(true); setError(''); setSuccess('');
    try {
      const d = await api.diagnose(session);
      setDiag(d);
      setMsgs((m) => [...m, { role: 'assistant', content: `Diagnosis ready: ${d.summary}`, ai: d.ai_used }]);
      setSuccess('Diagnosis saved. Review it below, then Book Mechanic if you want help.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Diagnosis failed. Please add more detail and retry.');
    } finally { setDiagLoading(false); }
  }

  async function onFile(f: File | undefined) {
    if (!f) return;
    if (!session) { setError('Send one chat message first so I can link your file to the session.'); return; }
    setError(''); setUploadPct(0);
    if (f.type.startsWith('image/')) {
      const url = URL.createObjectURL(f);
      setPreview(url);
    } else setPreview(null);
    try {
      const r = await api.upload(session, f, setUploadPct);
      setMsgs((m) => [...m, { role: 'user', content: `[Uploaded ${r.kind} · ${f.name}]` }, { role: 'assistant', content: r.note }]);
      setSuccess('File received and linked to your session.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload failed.');
    } finally { setUploadPct(null); }
  }

  async function submitBooking(e: React.FormEvent) {
    e.preventDefault();
    if (!booking.name.trim() || booking.name.trim().length < 2) { setError('Please enter your name.'); return; }
    if (!/^[6-9]\d{9}$/.test(booking.phone.replace(/\D/g, '').slice(-10))) { setError('Enter a valid 10-digit Indian mobile number.'); return; }
    if (booking.location.trim().length < 5) { setError('Please share a pickup location (min 5 characters).'); return; }
    setLoading(true); setError('');
    try {
      const b = await api.book({ session_id: session, diagnosis_id: diag?.id, ...booking, website: '' });
      setBookingDone(`Booking confirmed · ID ${b.id}. ${b.message || ''}`);
      setBookingId(b.id);
      setSuccess('Booking created successfully.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Booking failed.');
    } finally { setLoading(false); }
  }

  async function requestMechanic() {
    if (!diag) { setError('Get a diagnosis first, then request a nearby mechanic.'); return; }
    if (job && !TERMINAL_JOB.includes(job.status)) return;
    setJobBusy(true); setError(''); setSuccess('');
    try {
      const pos = await getPosition();
      setJobDemoPos(pos.demo);
      const skill = JOB_SKILLS.includes(diag.recommended_service) ? diag.recommended_service : 'general_repair';
      const created = await api.createJob({ session_id: session, skill, lat: pos.lat, lng: pos.lng });
      const started = await api.requestJob(created.job_id);
      setJob(started);
      try { localStorage.setItem('im-job', started.job_id); } catch { /* noop */ }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not request a mechanic. Call +91 6392077642.');
    } finally { setJobBusy(false); }
  }

  async function lookup() {
    if (!lookupId.trim()) { setError('Enter a booking ID to look up.'); return; }
    setError('');
    try {
      const b = await api.booking(lookupId.trim(), session);
      setBookingDone(`Found booking ${b.id} · ${b.service_type}, ${b.status}, ${b.location}.`);
    } catch {
      setError('Booking not found. Check the ID and try again.');
    }
  }

  return (
    <div role="dialog" aria-modal="true" aria-label="IM Buddy AI car mechanic chatbot" className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4">
      <div className="flex h-[94vh] w-full max-w-2xl flex-col overflow-hidden rounded-t-2xl border border-white/10 bg-neutral-950 sm:h-[85vh] sm:rounded-2xl">
        <div className="flex items-center justify-between gap-2 border-b border-white/10 bg-black px-4 py-3">
          <div>
            <p className="font-extrabold text-white">🤖 IM Buddy · AI Car Mechanic</p>
            <p className="text-xs text-neutral-400">Preliminary help only · Emergencies: <a className="font-bold text-amber-300" href={CONTACT.phoneHref}>{CONTACT.phoneDisplay}</a></p>
          </div>
          <button onClick={onClose} aria-label="Close chatbot" className="rounded-lg border border-white/15 px-3 py-2 text-sm font-bold text-white">✕</button>
        </div>

        <div className="grid grid-cols-2 gap-1 border-b border-white/10 bg-black/60 p-2 text-center text-xs font-bold sm:grid-cols-4">
          <a href={CONTACT.phoneHref} className="rounded-lg border border-white/15 px-2 py-2 text-white hover:border-amber-400/50">📞 Call</a>
          <a href={CONTACT.whatsapp} target="_blank" rel="noreferrer" className="rounded-lg border border-emerald-400/50 px-2 py-2 text-emerald-300">💬 WhatsApp</a>
          <button onClick={() => setShowBooking(true)} className="rounded-lg border border-white/15 px-2 py-2 text-white">🧰 Book</button>
          <button onClick={getDiagnosis} disabled={diagLoading} className="rounded-lg border border-white/15 px-2 py-2 text-white disabled:opacity-60">{diagLoading ? '…' : '🩺 Diagnose'}</button>
        </div>

        <div className="border-b border-white/10 px-3 py-2">
          {!editingVehicle && hasVehicle ? (
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs font-bold text-neutral-100">
                🚗 {vehicleSummary}
              </span>
              <button
                type="button"
                onClick={() => setEditingVehicle(true)}
                className="text-xs font-semibold text-amber-300 hover:underline"
              >
                Edit
              </button>
            </div>
          ) : (
            <>
              <div className="mb-1.5 flex items-center justify-between">
                <p className="text-xs font-bold text-neutral-400">Vehicle (optional · helps narrow diagnosis)</p>
                {hasVehicle && (
                  <button
                    type="button"
                    onClick={() => setEditingVehicle(false)}
                    className="text-xs font-semibold text-amber-300 hover:underline"
                  >
                    Done
                  </button>
                )}
              </div>
              <div className="grid grid-cols-3 gap-2">
                <input aria-label="Vehicle make" value={vehicle.vehicle_make} onChange={(e) => setVehicle({ ...vehicle, vehicle_make: e.target.value })} placeholder="Make (Maruti)" className="rounded-lg border border-white/10 bg-white/5 px-2 py-2 text-sm text-white placeholder:text-neutral-500" />
                <input aria-label="Vehicle model" value={vehicle.vehicle_model} onChange={(e) => setVehicle({ ...vehicle, vehicle_model: e.target.value })} placeholder="Model (Swift)" className="rounded-lg border border-white/10 bg-white/5 px-2 py-2 text-sm text-white placeholder:text-neutral-500" />
                <input aria-label="Vehicle year" value={vehicle.vehicle_year} onChange={(e) => setVehicle({ ...vehicle, vehicle_year: e.target.value })} placeholder="Year" inputMode="numeric" className="rounded-lg border border-white/10 bg-white/5 px-2 py-2 text-sm text-white placeholder:text-neutral-500" />
              </div>
            </>
          )}
        </div>

        <div ref={boxRef} className="flex-1 space-y-2 overflow-y-auto p-3" aria-live="polite">
          {msgs.length === 0 && (
            <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-sm text-neutral-300">
              <p className="font-bold text-white">Namaste! Describe your car problem to begin.</p>
              <p className="mt-1">Try: “Swift 2019 petrol won't start, clicking sound” or “steam from bonnet, temp gauge high”.</p>
              <div className="mt-2 flex flex-wrap gap-1">
                {["Won't start · clicking", 'Flat tyre on highway', 'Steam / overheating', 'Brake grinding noise'].map((s) => (
                  <button key={s} onClick={() => send(s)} className="rounded-full border border-amber-400/40 px-2 py-1 text-xs font-bold text-amber-300">{s}</button>
                ))}
              </div>
            </div>
          )}
          {msgs.map((m, i) => {
            const isLast = i === msgs.length - 1;
            const chips = isLast && m.role === 'assistant' && !m.escalation ? getQuickReplies(m.content) : [];
            return (
              <div key={i} className="space-y-2">
                <div className={`w-fit max-w-[80%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed ${m.role === 'user' ? 'ml-auto bg-amber-400 text-black' : 'bg-white/8 border border-white/10 text-neutral-100'}`}>
                  <p>{m.content}</p>
                  {m.ai && <p className="mt-1 text-[10px] opacity-70">AI-assisted</p>}
                </div>
                {chips.length > 0 && (
                  <div className="flex flex-wrap gap-1.5" aria-label="Quick reply options">
                    {chips.map((chip) => (
                      <button
                        key={chip}
                        type="button"
                        onClick={() => send(chip === 'All of these' ? 'all' : chip)}
                        disabled={loading}
                        className="rounded-full border border-amber-400/50 bg-amber-400/10 px-3 py-1.5 text-xs font-bold text-amber-200 hover:bg-amber-400/20 disabled:opacity-50"
                      >
                        {chip}
                      </button>
                    ))}
                  </div>
                )}
                {m.role === 'assistant' && m.escalation && (
                  <div className={`max-w-[95%] rounded-2xl border p-3 ${m.unsafe ? 'border-red-500/50 bg-red-500/10' : 'border-amber-400/40 bg-amber-400/5'}`} aria-label="Recommended action">
                    <p className="text-xs font-extrabold uppercase tracking-wide text-white">
                      {m.unsafe ? 'Safety alert · Do not drive' : 'Next step · Get help'}
                    </p>
                    <div className="mt-2 flex flex-col gap-2 sm:flex-row">
                      <button onClick={() => setShowBooking(true)} className="min-h-11 flex-1 rounded-xl bg-amber-400 px-3 py-2 text-sm font-extrabold text-black">🧰 Book Mechanic</button>
                      <a href={CONTACT.phoneHref} className="flex min-h-11 flex-1 items-center justify-center rounded-xl border border-amber-400/50 px-3 py-2 text-sm font-bold text-amber-300">📞 Call {CONTACT.phoneDisplay}</a>
                      <a href={CONTACT.whatsapp} target="_blank" rel="noreferrer" className="flex min-h-11 flex-1 items-center justify-center rounded-xl border border-emerald-400/50 px-3 py-2 text-sm font-bold text-emerald-300">💬 WhatsApp</a>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
          {loading && <p className="text-sm text-neutral-400" aria-label="Loading">IM Buddy is typing…</p>}
          {preview && <img src={preview} alt="Preview of your uploaded image" className="h-24 rounded-lg border border-white/15 object-cover" />}
          {uploadPct !== null && <p className="text-xs text-neutral-300">Uploading… {uploadPct}%</p>}

          {diag && (
            <article className="rounded-2xl border border-amber-400/30 bg-amber-400/5 p-4" aria-label="Diagnosis result">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-extrabold text-white">Diagnosis</h3>
                <Urgency level={diag.urgency} />
              </div>
              <p className="mt-2 text-sm text-neutral-200">{diag.summary}</p>
              {diag.possible_causes?.length > 0 && (
                <><p className="mt-2 text-xs font-bold text-neutral-400">POSSIBLE CAUSES</p>
                <ul className="list-disc pl-5 text-sm text-neutral-200">{diag.possible_causes.map((c) => <li key={c}>{c}</li>)}</ul></>
              )}
              {diag.next_steps?.length > 0 && (
                <><p className="mt-2 text-xs font-bold text-neutral-400">RECOMMENDED NEXT STEPS</p>
                <ol className="list-decimal pl-5 text-sm text-neutral-200">{diag.next_steps.map((s) => <li key={s}>{s}</li>)}</ol></>
              )}
              <p className="mt-2 text-sm"><span className="font-bold text-white">Service: </span><span className="text-amber-300">{diag.recommended_service.replace(/_/g, ' ')}</span></p>
              {diag.drive_guidance && <p className="mt-1 text-sm text-neutral-200"><strong>Drive guidance:</strong> {diag.drive_guidance}</p>}
              {diag.safety_warning && <p className="mt-1 rounded-lg border border-red-500/40 bg-red-500/10 p-2 text-sm text-red-200"><strong>Safety:</strong> {diag.safety_warning}</p>}
              <p className="mt-1 text-xs text-neutral-400">{diag.disclaimer || 'Preliminary remote assessment · not a confirmed inspection.'}</p>
              <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                <button onClick={() => setShowBooking(true)} className="min-h-11 rounded-xl bg-amber-400 px-4 py-2.5 font-extrabold text-black">🧰 Book Mechanic</button>
                <button onClick={requestMechanic} disabled={jobBusy || (!!job && !TERMINAL_JOB.includes(job.status))} className="min-h-11 rounded-xl border border-emerald-400/50 px-4 py-2.5 font-bold text-emerald-300 disabled:opacity-60">{jobBusy ? 'Finding mechanics…' : '📍 Request nearby mechanic'}</button>
                <a href={CONTACT.phoneHref} className="flex min-h-11 items-center justify-center rounded-xl border border-amber-400/50 px-4 py-2.5 text-center font-bold text-amber-300">📞 Call instead</a>
              </div>
              {jobDemoPos && !job && <p className="mt-1 text-[11px] text-neutral-500">Uses your browser location if allowed; otherwise the Sector 75 demo area.</p>}
            </article>
          )}

          {job && (
            <section className="rounded-2xl border border-emerald-400/30 bg-emerald-400/5 p-4" aria-label="Mechanic request status" role="status">
              <div className="flex items-center justify-between gap-2">
                <h3 className="font-extrabold text-white">Nearby mechanic</h3>
                <span className="inline-block rounded-full border border-emerald-400/40 bg-emerald-400/15 px-3 py-1 text-xs font-extrabold uppercase tracking-wide text-emerald-300">{job.status.replace(/_/g, ' ')}</span>
              </div>
              <p className="mt-2 text-sm text-neutral-200">{jobStatusText(job)}</p>
              <p className="mt-1 text-xs text-neutral-400">Skill: {job.skill.replace(/_/g, ' ')} · Job <span className="break-all">{job.job_id}</span></p>
              {jobDemoPos && <p className="mt-1 text-[11px] text-neutral-500">Searched around the Sector 75 demo area (browser location unavailable).</p>}
              {job.status === 'NO_MECHANIC_FOUND' && (
                <a href={CONTACT.phoneHref} className="mt-3 flex min-h-11 items-center justify-center rounded-xl bg-amber-400 px-4 py-2.5 font-extrabold text-black">📞 Call {CONTACT.phoneDisplay}</a>
              )}
            </section>
          )}

          {showBooking && (
            <form onSubmit={submitBooking} className="rounded-2xl border border-white/10 bg-white/5 p-4" aria-label="Book mechanic form">
              <h3 className="font-extrabold text-white">Book Mechanic</h3>
              <div className="mt-2 grid gap-2">
                <input aria-label="Your name" value={booking.name} onChange={(e) => setBooking({ ...booking, name: e.target.value })} placeholder="Full name" className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" required minLength={2} />
                <input aria-label="Phone number" value={booking.phone} onChange={(e) => setBooking({ ...booking, phone: e.target.value })} placeholder="10-digit mobile" inputMode="tel" className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" required />
                <select aria-label="Service type" value={booking.service_type} onChange={(e) => setBooking({ ...booking, service_type: e.target.value })} className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white">
                  <option value="battery_jumpstart">Battery jumpstart</option>
                  <option value="flat_tyre">Flat tyre</option>
                  <option value="towing">Towing</option>
                  <option value="fuel_delivery">Fuel delivery</option>
                  <option value="key_lockout">Key lockout</option>
                  <option value="general_repair">General repair</option>
                  <option value="inspection">Inspection</option>
                </select>
                <input aria-label="Pickup location" value={booking.location} onChange={(e) => setBooking({ ...booking, location: e.target.value })} placeholder="Pickup location / landmark" className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" required minLength={5} />
                <input aria-label="Vehicle details" value={booking.vehicle_details} onChange={(e) => setBooking({ ...booking, vehicle_details: e.target.value })} placeholder="Vehicle (e.g. Swift 2019 petrol)" className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" />
                <div>
                  <label htmlFor="scheduled_at" className="mb-1 block text-xs font-bold text-neutral-400">Preferred date & time (optional)</label>
                  <input id="scheduled_at" type="datetime-local" aria-label="Preferred appointment date and time" value={booking.scheduled_at} onChange={(e) => setBooking({ ...booking, scheduled_at: e.target.value })} min={new Date().toISOString().slice(0,16)} className="w-full rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white [color-scheme:dark]" />
                </div>
                <input aria-label="Notes" value={booking.notes} onChange={(e) => setBooking({ ...booking, notes: e.target.value })} placeholder="Notes (optional)" className="rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" />
                <input type="text" name="website" tabIndex={-1} autoComplete="off" className="hidden" aria-hidden="true" />
              </div>
              <div className="mt-3 flex gap-2">
                <button type="submit" disabled={loading} className="rounded-xl bg-amber-400 px-4 py-2.5 font-extrabold text-black disabled:opacity-60">{loading ? 'Booking…' : 'Confirm booking'}</button>
                <button type="button" onClick={() => setShowBooking(false)} className="rounded-xl border border-white/15 px-4 py-2.5 text-white">Cancel</button>
              </div>
              <div className="mt-4 border-t border-white/10 pt-3">
                <p className="text-xs font-bold text-neutral-300">Already have a booking?</p>
                <div className="mt-1 flex gap-2">
                  <input aria-label="Booking ID" value={lookupId} onChange={(e) => setLookupId(e.target.value)} placeholder="Paste booking ID" className="flex-1 rounded-lg border border-white/10 bg-black px-2 py-2 text-sm text-white" />
                  <button type="button" onClick={lookup} className="rounded-lg border border-white/15 px-3 py-2 text-sm font-bold text-white">Find</button>
                </div>
              </div>
            </form>
          )}
          {bookingDone && <p role="status" className="rounded-xl border border-emerald-400/40 bg-emerald-400/10 p-3 text-sm text-emerald-200">{bookingDone}{bookingId && <span className="mt-1 block text-xs">Save this ID to retrieve your booking via “Track existing booking”.</span>}</p>}

          {showLookup && !showBooking && (
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
              <div className="flex items-center justify-between">
                <p className="text-xs font-bold text-neutral-300">Track existing booking</p>
                <button type="button" onClick={() => setShowLookup(false)} className="text-xs text-neutral-400 hover:text-white">Hide</button>
              </div>
              <div className="mt-1 flex gap-2">
                <input aria-label="Booking ID" value={lookupId} onChange={(e) => setLookupId(e.target.value)} placeholder="Paste booking ID" className="flex-1 rounded-lg border border-white/10 bg-black px-2 py-2 text-sm text-white" />
                <button type="button" onClick={lookup} className="rounded-lg border border-white/15 px-3 py-2 text-sm font-bold text-white">Find</button>
              </div>
            </div>
          )}
        </div>

        {error && <p role="alert" className="border-t border-red-500/30 bg-red-500/10 px-4 py-2 text-sm text-red-200">{error}</p>}
        {success && <p role="status" className="border-t border-emerald-400/30 bg-emerald-400/10 px-4 py-2 text-sm text-emerald-200">{success}</p>}

        <div className="border-t border-white/10 bg-black p-3 pb-5">
          <div className="flex items-center gap-2">
            <label htmlFor="file" className="cursor-pointer rounded-lg border border-white/15 px-3 py-2.5 text-sm font-bold text-white" title="Upload image, audio or video">📎</label>
            <input id="file" type="file" className="hidden" accept="image/*,audio/*,video/*" onChange={(e) => onFile(e.target.files?.[0])} />
            <input aria-label="Type your car problem" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') send(); }} placeholder="Describe symptoms…" maxLength={2000} className="flex-1 rounded-lg border border-white/10 bg-white/5 px-3 py-2.5 text-sm text-white placeholder:text-neutral-500" />
            <button onClick={() => send()} disabled={loading} className="rounded-lg bg-amber-400 px-4 py-2.5 text-sm font-extrabold text-black disabled:opacity-60">Send</button>
          </div>
          <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-neutral-500">
            <p>Images/audio/video attach to your session for the mechanic. Media content is stored, not auto-diagnosed by AI.</p>
            <button type="button" onClick={() => setShowLookup((v) => !v)} className="shrink-0 font-semibold text-neutral-400 underline underline-offset-2 hover:text-amber-300">Track existing booking</button>
          </div>
        </div>
      </div>
    </div>
  );
}
