import {createAuthClient} from '@neon/auth';

// BioEZ's main process injects the Neon Auth URL (NEON_AUTH_BASE_URL) before this script.
declare const __BIOEZ_NEON_AUTH_URL__: string;
const auth = createAuthClient(__BIOEZ_NEON_AUTH_URL__);
import styles from './status.css?inline';
import logo from '../../assets/logo.svg?inline';

const style = document.createElement('style');
style.textContent = styles;
document.head.append(style);
const viewport = document.createElement('meta');
viewport.name = 'viewport';
viewport.content = 'width=device-width, initial-scale=1';
document.head.append(viewport);
document.body.innerHTML = '<main><header><img alt="">BioEZ</header><section role="status" aria-live="polite"><h1></h1><p></p></section></main>';
document.querySelector('img')!.src = logo;
const mode = new URLSearchParams(location.search).get('mode') === 'email' ? 'email' : 'google';
function showState(state: string, title: string, detail: string) {
  document.querySelector('main')!.dataset.state = state;
  document.querySelector('h1')!.textContent = title;
  document.querySelector('p')!.textContent = detail;
  document.title = title + ' | BioEZ';
}
async function finishSession() {
  const session = await auth.getSession();
  if (session.error || !session.data?.user) throw Error('Could not confirm your session.');
  const {data} = await auth.token();
  if (!data?.token) throw Error('Could not issue a session token.');
  const response = await fetch(new URL('complete', location.href.split('?')[0]), {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:data.token})});
  if (!response.ok) throw Error('Could not send your sign-in back to BioEZ.');
  showState('success', 'You Are Signed In', 'Close this tab and return to the BioEZ desktop app.');
}
function renderEmailForm() {
  let creating = false;
  showState('pending', 'Sign in with Email', 'Use your BioEZ email and password.');
  const section = document.querySelector('section')!;
  const form = document.createElement('form');
  form.style.cssText = 'display:grid;gap:10px;margin-top:14px;text-align:left';
  form.innerHTML = [
    '<label id="name-wrap" style="display:none">Name<br><input name="name" autocomplete="name" style="width:100%;padding:8px;margin-top:4px"></label>',
    '<label>Email<br><input name="email" type="email" required autocomplete="email" style="width:100%;padding:8px;margin-top:4px"></label>',
    '<label>Password<br><input name="password" type="password" required minlength="8" autocomplete="current-password" style="width:100%;padding:8px;margin-top:4px"></label>',
    '<button type="submit" style="padding:10px;font-weight:600;cursor:pointer">Sign in</button>',
    '<button type="button" id="toggle" style="padding:6px;background:none;border:0;color:inherit;text-decoration:underline;cursor:pointer">Create an account instead</button>',
    '<p id="form-error" role="alert" style="margin:0;color:#ff8a8a"></p>'
  ].join('');
  section.append(form);
  const nameWrap = form.querySelector<HTMLLabelElement>('#name-wrap')!;
  const submit = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;
  const toggle = form.querySelector<HTMLButtonElement>('#toggle')!;
  const err = form.querySelector<HTMLParagraphElement>('#form-error')!;
  toggle.addEventListener('click', () => {
    creating = !creating;
    nameWrap.style.display = creating ? 'block' : 'none';
    submit.textContent = creating ? 'Create account' : 'Sign in';
    toggle.textContent = creating ? 'Already have an account? Sign in' : 'Create an account instead';
    err.textContent = '';
  });
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    err.textContent = '';
    submit.disabled = true;
    const fd = new FormData(form);
    const email = String(fd.get('email') || '').trim();
    const password = String(fd.get('password') || '');
    const name = String(fd.get('name') || '').trim();
    try {
      const result = creating
        ? await auth.signUp.email({email, password, name: name || email.split('@')[0]})
        : await auth.signIn.email({email, password});
      if (result.error) {
        err.textContent = result.error.message || (creating ? 'Could not create your account.' : 'Wrong email or password.');
        submit.disabled = false;
        return;
      }
      form.remove();
      showState('pending', 'Finishing Sign-In…', 'Sending your session back to BioEZ.');
      await finishSession();
    } catch {
      err.textContent = 'Check your connection and try again.';
      submit.disabled = false;
    }
  });
}
async function authenticate() {
  if (!location.pathname.endsWith('/finish')) {
    if (mode === 'email') {
      renderEmailForm();
      return;
    }
    showState('pending', 'Signing In…', 'Connecting your Google account to BioEZ.');
    const callbackURL = new URL('finish', location.href.split('?')[0]).href;
    const result = await auth.signIn.social({provider:'google', callbackURL});
    if (result.error) throw Error();
    return;
  }
  showState('pending', 'Signing In…', 'Connecting your Google account to BioEZ.');
  await finishSession();
}
authenticate().catch(() => { showState('error', 'Sign-In Did Not Finish', 'Return to BioEZ and try signing in again.'); });
