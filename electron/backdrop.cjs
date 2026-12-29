// The main window uses an opaque dark surface (#100c14), so the backdrop behind the
// BioEZ wordmark is always dark. Never spawn osascript or sips subprocesses on window
// load, move, resize, focus, or periodic intervals.
function watchBackdrop(window, send) {
  let closed = false;
  let sent = false;
  const onLoad = () => {
    if (closed || sent) return;
    if (window?.isDestroyed?.()) return;
    sent = true;
    send('dark');
  };
  const onClosed = () => {
    closed = true;
    window?.webContents?.off?.('did-finish-load', onLoad);
    window?.off?.('closed', onClosed);
  };
  window?.webContents?.on?.('did-finish-load', onLoad);
  window?.on?.('closed', onClosed);
}

module.exports = { watchBackdrop };
