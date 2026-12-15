/**
 * Oculiz's outgoing mail: the "you're on the list" confirmation, sent from
 * hello@oculiz.com through its Zoho mailbox (SMTP over TLS).
 *
 * Needs two things on the worker, both optional until set:
 *   secret  ZOHO_SMTP_PASSWORD   an app password for the mailbox (Zoho: My Account >
 *                                Security > App Passwords)
 *   vars    MAIL_FROM, ZOHO_SMTP_HOST, ZOHO_SMTP_USER (wrangler.toml)
 * With no password nothing is sent and nothing fails: sign-ups wait, marked
 * unsent, and go out the first time the sweep runs after the password is set.
 */

const enc = new TextEncoder();
const dec = new TextDecoder();

export function mailReady(env) {
  return !!(env.ZOHO_SMTP_PASSWORD && (env.ZOHO_SMTP_USER || env.MAIL_FROM));
}

// ---------------------------------------------------------------- the message
const PLATFORM = { Mac: "Mac", Windows: "Windows", Both: "Windows and Mac" };

function firstName(name) {
  let f = String(name || "").trim().split(/\s+/)[0] || "";
  f = f.replace(/[^\p{L}\p{M}'’.-]/gu, "");
  if (f && f === f.toLowerCase()) f = f[0].toUpperCase() + f.slice(1);
  return f.slice(0, 40);
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/**
 * Subject, plain text and HTML for one person.
 * Why it is written this way:
 *  - It confirms at once and names what they chose ("Oculiz for Mac"), so they know the
 *    sign-up worked and was understood.
 *  - It says what Oculiz is in the site's own words, and what happens next, so there is
 *    nothing left to wonder about.
 *  - It asks for one small thing: reply with what you'd point at. People who answer feel
 *    part of it, we learn what to build, and replies tell mail providers this is wanted mail.
 *  - Everything in it is true today: no dates, no counts, no invented urgency.
 */
export function welcomeMessage({ name, wants, email }) {
  const first = firstName(name);
  const hi = first ? `Hi ${first},` : "Hi,";
  const forWhat = PLATFORM[wants] || "your computer";
  const subject = first ? `You're on the Oculiz list, ${first}` : "You're on the Oculiz list";
  const preheader = `Your spot for Oculiz on ${forWhat} is saved. One thing to know, and one small favour.`;

  const text = [
    hi,
    "",
    `You're on the list. Your spot for Oculiz on ${forWhat} is saved.`,
    "",
    "In case you landed on us in a hurry: Oculiz sits beside your cursor. Point at anything on your screen, say \"this\", and it knows what you mean. Then it answers, shows you how, or does it for you.",
    "",
    "WHAT HAPPENS NEXT",
    `1. We finish Oculiz for ${forWhat}.`,
    "2. You get one email from us the moment it's ready for you. People on this list hear first.",
    "3. Until then, nothing. No newsletter, no noise.",
    "",
    "ONE SMALL FAVOUR",
    "Hit reply and tell us the one thing on your computer you wish you could just point at and get help with. It goes straight to us, and we read every answer. It shapes what we build first.",
    "",
    "One more thing worth knowing: Oculiz looks at your screen when you ask. Not before.",
    "",
    "Thanks for being early.",
    "The Oculiz team",
    "https://oculiz.com",
    "",
    "---",
    `You got this because ${email} joined the Oculiz waitlist at oculiz.com. Reply "stop" and we'll remove you.`,
  ].join("\n");

  const mint = "#1fe3a1", ink = "#070908", card = "#0d1110", line = "#1c2421", body = "#c9d2ce", head = "#f1f4f2", muted = "#8a9691";
  const sans = "'Segoe UI',Helvetica,Arial,sans-serif";
  const serif = "Georgia,'Times New Roman',serif";
  const step = (n, t) => `<tr><td valign="top" style="width:30px;padding:0 0 12px 0;font:600 14px ${sans};color:${mint}">${n}</td>`
    + `<td valign="top" style="padding:0 0 12px 0;font:400 15px/1.55 ${sans};color:${body}">${t}</td></tr>`;

  const html = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light"><meta name="supported-color-schemes" content="dark light">
<title>${esc(subject)}</title></head>
<body style="margin:0;padding:0;background:${ink};-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:${ink}">${esc(preheader)}&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;&#847;&zwnj;&nbsp;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="${ink}" style="background:${ink}"><tr><td align="center" style="padding:28px 14px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px">
  <tr><td align="center" style="padding:6px 0 26px">
    <img src="https://oculiz.com/assets/mail-ring.png" width="72" alt="" style="display:block;border:0;outline:none;margin:0 auto 14px;width:72px;height:auto">
    <img src="https://oculiz.com/assets/mail-wordmark.png" width="190" alt="OCULIZ" style="display:block;border:0;outline:none;margin:0 auto;width:190px;height:auto;font:600 20px ${sans};letter-spacing:6px;color:${head}">
  </td></tr>
  <tr><td bgcolor="${card}" style="background:${card};border:1px solid ${line};border-radius:16px;padding:34px 32px 30px">
    <p style="margin:0 0 6px;font:600 12px ${sans};letter-spacing:.14em;text-transform:uppercase;color:${mint}">You're on the list</p>
    <h1 style="margin:0 0 18px;font:400 28px/1.22 ${serif};color:${head}">${esc(hi)}<br>your spot is saved.</h1>
    <p style="margin:0 0 22px;font:400 16px/1.6 ${sans};color:${body}">You asked for <b style="color:${head};font-weight:600">Oculiz for ${esc(forWhat)}</b>, and you're on the list for it. In case you landed on us in a hurry: Oculiz sits beside your cursor. Point at anything on your screen, say <i style="font-family:${serif};color:${head}">&ldquo;this&rdquo;</i>, and it knows what you mean. Then it answers, shows you how, or does it for you.</p>

    <p style="margin:26px 0 12px;font:600 12px ${sans};letter-spacing:.14em;text-transform:uppercase;color:${muted}">What happens next</p>
    <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%">
      ${step("1", `We finish Oculiz for ${esc(forWhat)}.`)}
      ${step("2", "You get one email from us the moment it&rsquo;s ready for you. People on this list hear first.")}
      ${step("3", "Until then, nothing. No newsletter, no noise.")}
    </table>

    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:14px"><tr><td style="border:1px solid ${line};border-left:3px solid ${mint};border-radius:10px;padding:18px 20px;background:#0a0f0d">
      <p style="margin:0 0 6px;font:600 15px ${sans};color:${head}">One small favour</p>
      <p style="margin:0;font:400 15px/1.6 ${sans};color:${body}">Hit reply and tell us the one thing on your computer you wish you could just point at and get help with. It comes straight to us, we read every answer, and it shapes what we build first.</p>
    </td></tr></table>

    <p style="margin:24px 0 0;font:400 14px/1.6 ${sans};color:${muted}">One more thing worth knowing: Oculiz looks at your screen when you ask. Not before.</p>
    <p style="margin:26px 0 0;font:400 16px/1.5 ${sans};color:${body}">Thanks for being early.<br><span style="color:${head}">The Oculiz team</span></p>
  </td></tr>
  <tr><td align="center" style="padding:22px 10px 8px;font:400 12px/1.7 ${sans};color:${muted}">
    <a href="https://oculiz.com" style="color:${mint};text-decoration:none">oculiz.com</a> &nbsp;&middot;&nbsp; <a href="mailto:hello@oculiz.com" style="color:${muted};text-decoration:none">hello@oculiz.com</a><br>
    You got this because ${esc(email)} joined the Oculiz waitlist. Reply &ldquo;stop&rdquo; and we&rsquo;ll remove you.
  </td></tr>
</table></td></tr></table></body></html>`;

  return { subject, text, html };
}

// ----------------------------------------------------------------- the SMTP leg
const b64 = (s) => {
  const bytes = typeof s === "string" ? enc.encode(s) : s;
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
};
const wrap76 = (s) => s.replace(/.{1,76}/g, "$&\r\n").trimEnd();
const cleanHeader = (s) => String(s).replace(/[\r\n\u0000-\u001f]+/g, " ").trim();

/** The full RFC 5322 message: text and html alternatives, UTF-8, base64. */
export function buildMime({ from, fromName, to, subject, text, html, host }) {
  const boundary = "oculiz-" + crypto.randomUUID().replace(/-/g, "");
  const head = [
    `From: ${fromName ? `"${cleanHeader(fromName).replace(/"/g, "")}" ` : ""}<${cleanHeader(from)}>`,
    `To: <${cleanHeader(to)}>`,
    `Reply-To: <${cleanHeader(from)}>`,
    `Subject: =?UTF-8?B?${b64(cleanHeader(subject))}?=`,
    `Date: ${new Date().toUTCString().replace("GMT", "+0000")}`,
    `Message-ID: <${crypto.randomUUID()}@${host || "oculiz.com"}>`,
    `List-Unsubscribe: <mailto:${cleanHeader(from)}?subject=stop>`,
    "MIME-Version: 1.0",
    `Content-Type: multipart/alternative; boundary="${boundary}"`,
  ].join("\r\n");
  const part = (type, content) => `--${boundary}\r\nContent-Type: ${type}; charset=UTF-8\r\nContent-Transfer-Encoding: base64\r\n\r\n${wrap76(b64(content))}\r\n`;
  return `${head}\r\n\r\n${part("text/plain", text)}${part("text/html", html)}--${boundary}--\r\n`;
}

/**
 * Sends one message over implicit-TLS SMTP (port 465) with AUTH LOGIN.
 * `open` is the socket opener (Cloudflare's connect); tests pass their own.
 */
export async function smtpSend(env, { to, subject, text, html }, open) {
  const user = env.ZOHO_SMTP_USER || env.MAIL_FROM;
  const from = env.MAIL_FROM || user;
  const hostName = env.ZOHO_SMTP_HOST || "smtppro.zoho.in";
  if (!open) open = (await import("cloudflare:sockets")).connect;
  const socket = open({ hostname: hostName, port: Number(env.ZOHO_SMTP_PORT) || 465 }, { secureTransport: "on", allowHalfOpen: false });
  const reader = socket.readable.getReader();
  const writer = socket.writable.getWriter();
  let buf = "";

  const reply = async () => {
    for (;;) {
      const m = buf.match(/^(?:\d{3}-[^\n]*\n)*(\d{3}) [^\n]*\n/);
      if (m) { const out = buf.slice(0, m[0].length); buf = buf.slice(m[0].length); return { code: Number(m[1]), text: out.trim() }; }
      const { value, done } = await reader.read();
      if (done) throw new Error("the mail server closed the connection");
      buf += dec.decode(value, { stream: true }).replace(/\r/g, "");
    }
  };
  const expect = async (ok, what) => {
    const r = await reply();
    if (!ok.includes(r.code)) throw new Error(`${what}: ${r.text.slice(0, 160)}`);
    return r;
  };
  const say = (line) => writer.write(enc.encode(line + "\r\n"));

  const work = (async () => {
    await expect([220], "greeting");
    await say("EHLO oculiz.com"); await expect([250], "EHLO");
    await say("AUTH LOGIN"); await expect([334], "AUTH");
    await say(b64(user)); await expect([334], "user name");
    await say(b64(env.ZOHO_SMTP_PASSWORD)); await expect([235], "login (check the mailbox app password)");
    await say(`MAIL FROM:<${cleanHeader(from)}>`); await expect([250], "MAIL FROM");
    await say(`RCPT TO:<${cleanHeader(to)}>`); await expect([250, 251], "RCPT TO");
    await say("DATA"); await expect([354], "DATA");
    const mime = buildMime({ from, fromName: "Oculiz", to, subject, text, html, host: from.split("@")[1] });
    await writer.write(enc.encode(mime.replace(/^\./gm, "..") + ".\r\n"));
    await expect([250], "the message");
    await say("QUIT").catch(() => {});
  })();
  let timer;
  const limit = new Promise((_, rej) => { timer = setTimeout(() => rej(new Error("the mail server took too long")), 20000); });
  try {
    await Promise.race([work, limit]);
  } finally {
    clearTimeout(timer);
    try { reader.releaseLock(); writer.releaseLock(); await socket.close(); } catch { /* already closed */ }
  }
}

// ---------------------------------------------------------- the welcome, per person
const MAX_TRIES = 6;

/** Does this address's domain take mail at all? (Catches typos like "gmai.com".) */
async function domainTakesMail(email) {
  const domain = email.split("@").pop();
  try {
    const r = await fetch(`https://cloudflare-dns.com/dns-query?name=${encodeURIComponent(domain)}&type=MX`, { headers: { accept: "application/dns-json" } });
    const j = await r.json();
    if (j.Status === 3) return false; // no such domain
    return j.Status === 0 ? (j.Answer || []).some((a) => a.type === 15) : true;
  } catch { return true; } // can't tell: try anyway
}

/**
 * Sends one person's welcome, once. The row is claimed first so the sign-up
 * request and the sweep can never both send it; a failure releases the claim
 * and is retried by the sweep up to MAX_TRIES times.
 * Returns "sent" | "skipped" | "failed".
 */
export async function sendWelcome(env, row, open) {
  if (!mailReady(env)) return "skipped";
  const t = Date.now();
  const claim = await env.DB.prepare(
    "UPDATE waitlist SET welcome_claimed_at = ?, welcome_tries = COALESCE(welcome_tries, 0) + 1 WHERE email = ? AND welcomed_at IS NULL"
    + " AND COALESCE(welcome_tries, 0) < ? AND (welcome_claimed_at IS NULL OR welcome_claimed_at < ?)",
  ).bind(t, row.email, MAX_TRIES, t - 10 * 60 * 1000).run();
  if (!(claim.meta && claim.meta.changes)) return "skipped";
  try {
    if (!(await domainTakesMail(row.email))) {
      await env.DB.prepare("UPDATE waitlist SET welcome_tries = ?, welcome_claimed_at = NULL, welcome_error = ? WHERE email = ?")
        .bind(MAX_TRIES, "that email's domain has no mail server (typo?)", row.email).run();
      return "skipped";
    }
    await smtpSend(env, { to: row.email, ...welcomeMessage(row) }, open);
    await env.DB.prepare("UPDATE waitlist SET welcomed_at = ?, welcome_claimed_at = NULL, welcome_error = NULL WHERE email = ?").bind(Date.now(), row.email).run();
    return "sent";
  } catch (e) {
    const why = String((e && e.message) || e).slice(0, 200);
    console.log("welcome email failed:", row.email.replace(/^(.).*(@.*)$/, "$1***$2"), why);
    await env.DB.prepare("UPDATE waitlist SET welcome_claimed_at = NULL, welcome_error = ? WHERE email = ?").bind(why, row.email).run();
    return "failed";
  }
}

/** The sweep: everyone not yet welcomed (new sign-ups whose send failed, and the backlog). */
export async function sendPendingWelcomes(env, limit = 8, open) {
  if (!mailReady(env)) return { sent: 0, failed: 0, waiting: "no mail password set" };
  const { results } = await env.DB.prepare(
    "SELECT email, name, wants FROM waitlist WHERE welcomed_at IS NULL AND COALESCE(welcome_tries, 0) < ?"
    + " AND (welcome_claimed_at IS NULL OR welcome_claimed_at < ?) ORDER BY created_at LIMIT ?",
  ).bind(MAX_TRIES, Date.now() - 10 * 60 * 1000, limit).all();
  const out = { sent: 0, failed: 0 };
  for (const row of results || []) {
    const r = await sendWelcome(env, row, open);
    if (r === "sent") out.sent++; else if (r === "failed") out.failed++;
  }
  return out;
}
