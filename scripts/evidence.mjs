// Saves a picture as test evidence. Capturing can time out on machines without a graphics card (GitHub's Intel Macs);
// that is reported but fails nothing, because the checks around it are what test the app.
export async function evidence(target,options){
  try{await target.screenshot({timeout:15000,...options});}
  catch(error){
    if(error.name!=='TimeoutError')throw error;
    console.warn('Evidence picture skipped (capture timed out): '+options.path);
  }
}
