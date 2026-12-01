/* ==========================================================================
   Oculiz site config. The only file you need to edit to go live.

   waitlistEndpoint
     Oculiz's own server (the Cloudflare Worker's /waitlist route). It keeps
     each sign-up and forwards it to the team's Google Sheet, server to
     server, so this page never talks to Google or a location service.
     Leave it empty and:
       - opened from your computer (file:// or localhost) the form shows the
         confirmation but only keeps the email in this browser.
       - on the live site the form falls back to opening a pre-filled email
         to fallbackEmail, so no signup is ever lost.
   ========================================================================== */
window.OCULIZ_CONFIG = {
  waitlistEndpoint: "https://oculiz-server.oculiz-server.workers.dev/waitlist",
  fallbackEmail: "hello@oculiz.com",
};
