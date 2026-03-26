document.body.style.cssText = 'background-color: orange !important;';
console.log('ORANGE BACKGROUND APPLIED');
const d = document.createElement('div');
d.id = 'debug-orange';
d.innerText = 'ORANGE';
document.body.appendChild(d);
