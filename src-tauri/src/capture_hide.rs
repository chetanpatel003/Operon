//! Oculiz's own windows are left out of the pictures Oculiz takes for the AI, and stay in the user's own screenshots
//! and recordings. Two can ask for it: the companion page (once, at the start of a turn) and the backend (around every
//! picture, over the shell socket; bug 151). They stay hidden while either still wants it, so one that is done never
//! puts the drawings back into the other's picture.

use std::sync::Mutex;
use std::time::{Duration, Instant};

/// Whoever asked and never took it back (a page reload, a backend that stopped) is forgotten after this.
pub const LIMIT: Duration = Duration::from_secs(12);

#[derive(Clone, Copy)]
pub enum By {
    Page = 0,
    Picture = 1,
}

struct Hold([Option<Instant>; 2]);

impl Hold {
    fn ask(&mut self, by: By, hidden: bool, now: Instant) {
        self.0[by as usize] = hidden.then_some(now);
    }

    fn hidden(&self, now: Instant) -> bool {
        self.0.iter().flatten().any(|at| now.duration_since(*at) < LIMIT)
    }
}

static HOLD: Mutex<Hold> = Mutex::new(Hold([None, None]));

/// Records what `by` asks and applies what follows for the windows; asked again, and applied, once LIMIT is over.
pub fn ask(by: By, hidden: bool, apply: fn(bool)) {
    if let Ok(mut h) = HOLD.lock() {
        h.ask(by, hidden, Instant::now());
        apply(h.hidden(Instant::now())); // under the lock: two asks are applied in the order they were made
    }
    if hidden {
        std::thread::spawn(move || {
            std::thread::sleep(LIMIT);
            if let Ok(h) = HOLD.lock() {
                apply(h.hidden(Instant::now()));
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hidden_while_either_still_wants_it() {
        let (t, mut h) = (Instant::now(), Hold([None, None]));
        assert!(!h.hidden(t));
        h.ask(By::Picture, true, t);
        h.ask(By::Page, true, t);
        h.ask(By::Page, false, t);
        assert!(h.hidden(t));
        h.ask(By::Picture, false, t);
        assert!(!h.hidden(t));
    }

    #[test]
    fn never_hidden_for_good() {
        let (t, mut h) = (Instant::now(), Hold([None, None]));
        h.ask(By::Page, true, t);
        assert!(h.hidden(t + LIMIT / 2) && !h.hidden(t + LIMIT));
        h.ask(By::Picture, true, t + LIMIT); // the page's ran out: a picture taken later hides them again
        assert!(h.hidden(t + LIMIT));
    }
}
