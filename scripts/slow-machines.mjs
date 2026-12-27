// GitHub's Intel Macs have no graphics card, so every frame is drawn slowly in software. A click waits until its
// target stops moving, and the app's animations could use up that whole wait. The desktop checks therefore run in
// the app's own reduced-motion mode and give each action more time.
export async function calmWindow(page){
  page.setDefaultTimeout(60000);
  await page.emulateMedia({reducedMotion:'reduce'});
  if(!await page.evaluate(()=>matchMedia('(prefers-reduced-motion: reduce)').matches))throw new Error('The desktop check is not running in reduced-motion mode.');
}
