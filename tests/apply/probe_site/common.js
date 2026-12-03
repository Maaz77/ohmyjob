/* exported log -- called from inline onclick handlers in the probe pages */
function log(s){var l=document.getElementById('log');if(l)l.textContent+=s+'\n';}
