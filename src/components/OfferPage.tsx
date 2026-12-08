import { useEffect, useState } from 'react';
import { ApiError, CONTACT, Offer, api } from '../api';

/**
 * Mechanic accept page for a Phase 3 offer.
 *
 * Deep link form: /offer/<offer_id>?mechanic_id=<id>&token=<hmac>
 * (also accepts /#/offer/<offer_id>?...). The token is bound to
 * (offer, mechanic, expiry) — see backend/app/dispatch/security.py.
 * Without a link, a mechanic can enter their ID to list pending offers.
 */
function parseLink(): { offerId: string; mechanicId: string; token: string } {
  const path = window.location.pathname + window.location.hash;
  const m = path.match(/\/offer\/([^/?#]+)/);
  const offerId = m ? decodeURIComponent(m[1]) : '';
  const hashQuery = window.location.hash.split('?')[1] || '';
  const params = new URLSearchParams(window.location.search || hashQuery);
  return {
    offerId,
    mechanicId: params.get('mechanic_id') || '',
    token: params.get('token') || '',
  };
}

function skillsLabel(expiresAt: number): string {
  const left = Math.max(0, expiresAt - Math.floor(Date.now() / 1000));
  return left > 0 ? `Expires in ${left}s` : 'This offer has expired';
}

export default function OfferPage({ onHome }: { onHome: () => void }) {
  const [link] = useState(parseLink);
  const [mechanicId, setMechanicId] = useState(link.mechanicId);
  const [offers, setOffers] = useState<Offer[]>(link.offerId ? [] : []);
  const [selected, setSelected] = useState<Offer | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState('');

  useEffect(() => {
    if (!link.offerId || !link.mechanicId) return;
    api.mechanicOffers(link.mechanicId).then((r) => {
      const mine = r.offers.find((o) => o.offer_id === link.offerId);
      if (mine) setSelected(mine);
      setOffers(r.offers);
    }).catch(() => { /* fall through to manual entry below */ });
  }, [link.offerId, link.mechanicId]);

  const active: Offer | null = selected ?? (link.offerId
    ? { offer_id: link.offerId, job_id: '', mechanic_id: mechanicId || link.mechanicId, status: 'PENDING', expires_at: 0, created_at: 0, token: link.token || undefined }
    : null);

  async function loadOffers() {
    setError(''); setResult('');
    const id = mechanicId.trim();
    if (!id) { setError('Enter your mechanic ID first.'); return; }
    setBusy(true);
    try {
      const r = await api.mechanicOffers(id);
      setOffers(r.offers);
      setSelected(r.offers[0] ?? null);
      if (!r.offers.length) setResult('No pending offers for this mechanic right now.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load offers.');
    } finally { setBusy(false); }
  }

  async function act(kind: 'accept' | 'decline') {
    if (!active) return;
    const mid = (mechanicId || active.mechanic_id).trim();
    if (!mid) { setError('Enter your mechanic ID.'); return; }
    setBusy(true); setError(''); setResult('');
    try {
      const fn = kind === 'accept' ? api.acceptOffer : api.declineOffer;
      const r = await fn(active.offer_id, mid, active.token || link.token || null);
      setResult(kind === 'accept'
        ? `Accepted. Job ${r.job.job_id} is now ${r.job.status}. Wait for the driver to contact you (number is shared only after acceptance in a later phase).`
        : `Declined. The job moves to the next mechanic. Thank you.`);
      setSelected(null);
    } catch (e) {
      const reason = e instanceof ApiError ? e.reason : undefined;
      const msg = e instanceof Error ? e.message : 'Action failed.';
      const friendly = reason === 'expired' ? 'This offer expired — the job has moved to the next mechanic.'
        : reason === 'taken' ? 'Another mechanic accepted this job first.'
        : reason === 'not_pending' ? 'This offer is no longer open.'
        : msg;
      setError(friendly);
    } finally { setBusy(false); }
  }

  return (
    <main className="mx-auto max-w-xl px-4 py-10 text-neutral-100" aria-labelledby="offer-h">
      <button onClick={onHome} className="mb-6 rounded-lg border border-white/15 px-3 py-2 text-sm font-bold text-white">← Instant Mechanic</button>
      <h1 id="offer-h" className="text-2xl font-extrabold text-white">🛠️ Mechanic offer</h1>
      <p className="mt-2 text-sm text-neutral-400">
        Review the job below. Accepting is final — only one mechanic can win a job.
        No driver phone number or exact address is shown here.
      </p>

      {!link.offerId && (
        <section className="mt-6 rounded-2xl border border-white/10 bg-white/5 p-4" aria-label="Find my offers">
          <label htmlFor="mid" className="text-xs font-bold text-neutral-300">YOUR MECHANIC ID</label>
          <div className="mt-2 flex gap-2">
            <input id="mid" value={mechanicId} onChange={(e) => setMechanicId(e.target.value)} placeholder="e.g. m1" className="min-h-11 flex-1 rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" />
            <button onClick={loadOffers} disabled={busy} className="min-h-11 rounded-lg bg-amber-400 px-4 text-sm font-extrabold text-black disabled:opacity-60">Load offers</button>
          </div>
          <p className="mt-2 text-xs text-neutral-500">Demo mechanics register with IDs such as m1/m2. Real mechanic login comes with Cognito (later phase).</p>
        </section>
      )}

      {offers.length > 0 && (
        <div className="mt-4 space-y-2" role="list" aria-label="Pending offers">
          {offers.map((o) => (
            <button key={o.offer_id} role="listitem" onClick={() => setSelected(o)}
              className={`block min-h-11 w-full rounded-xl border px-3 py-2 text-left text-sm ${active?.offer_id === o.offer_id ? 'border-amber-400/60 bg-amber-400/10 text-white' : 'border-white/10 bg-white/5 text-neutral-200'}`}>
              Job {o.job_id || o.offer_id} · {skillsLabel(o.expires_at)}
            </button>
          ))}
        </div>
      )}

      {active && (
        <section className="mt-6 rounded-2xl border border-amber-400/30 bg-amber-400/5 p-4" aria-label="Offer details">
          <p className="text-sm"><span className="font-bold text-white">Offer:</span> <span className="break-all text-neutral-200">{active.offer_id}</span></p>
          {active.job_id && <p className="mt-1 text-sm"><span className="font-bold text-white">Job:</span> <span className="break-all text-neutral-200">{active.job_id}</span></p>}
          <p className="mt-1 text-sm"><span className="font-bold text-white">Mechanic:</span> {active.mechanic_id || mechanicId || '(enter below)'}</p>
          {active.expires_at > 0 && <p className="mt-1 text-sm text-amber-300">{skillsLabel(active.expires_at)}</p>}
          {!link.mechanicId && (
            <div className="mt-3">
              <label htmlFor="mid2" className="text-xs font-bold text-neutral-300">MECHANIC ID FOR THIS OFFER</label>
              <input id="mid2" value={mechanicId} onChange={(e) => setMechanicId(e.target.value)} placeholder="e.g. m1" className="mt-1 min-h-11 w-full rounded-lg border border-white/10 bg-black px-3 py-2 text-sm text-white" />
            </div>
          )}
          <div className="mt-4 flex gap-2">
            <button onClick={() => act('accept')} disabled={busy} className="min-h-11 flex-1 rounded-xl bg-amber-400 px-4 py-2.5 font-extrabold text-black disabled:opacity-60">{busy ? 'Working…' : '✓ Accept job'}</button>
            <button onClick={() => act('decline')} disabled={busy} className="min-h-11 flex-1 rounded-xl border border-white/15 px-4 py-2.5 font-bold text-white disabled:opacity-60">Decline</button>
          </div>
        </section>
      )}

      {error && <p role="alert" className="mt-4 rounded-xl border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200">{error}</p>}
      {result && <p role="status" className="mt-4 rounded-xl border border-emerald-400/40 bg-emerald-400/10 p-3 text-sm text-emerald-200">{result}</p>}

      <p className="mt-6 text-xs text-neutral-500">
        Need help? Call <a className="font-bold text-amber-300" href={CONTACT.phoneHref}>{CONTACT.phoneDisplay}</a>. Offers expire automatically if unanswered — declining is always safe.
      </p>
    </main>
  );
}
