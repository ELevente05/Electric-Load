'use strict';

const $ = id => document.getElementById(id);
const fmt = (n, digits = 2, unit = '') => Number.isFinite(n) ? n.toFixed(digits) + unit : '—';
const pins = [
  ['control_mv','CONTROL_V',1], ['shunt1_mv','SHUNT_V1',2],
  ['overc_mv','OVERC_SET',6], ['combined_mv','Combined',7],
  ['flt_tor_mv','FLT_TOR',14], ['ts1_mv','TS1',15], ['ts2_mv','TS2',17],
  ['ts3_mv','TS3',16], ['ts4_mv','TS4',18]
];
const physical = [
  ['voltage_v','Voltage','V'], ['current_a','Current','A'], ['power_w','Power','W'],
  ['cell_c','Cell','°C'], ['switch_c','Switch','°C'], ['requested_a','Requested','A']
];
const hardware = [pins[0], pins[1], pins[3], pins[2], ...pins.slice(4)].map(([k,label]) => [k,label,'mV']);
hardware.push(['vbus_v','U2 bus','V']);
let state = {source:'offline',state:'offline',run:'',count:0};
let rows = [], profile = null, signals = [], view = 'bench', busy = false;
let traceMode = '', lastPlan = '', loading = false, edited = false;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

async function request(data, file) {
  const response = await fetch(file ? '/profile' : '/api', {
    method:'POST', headers:{'X-Station':'1'}, body:file || JSON.stringify(data),
    signal: AbortSignal.timeout(file ? 10000 : 2500)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Station error');
  return result;
}

function error(text = '') {
  $('error').textContent = text;
  $('error').hidden = !text;
}

async function action(op, args = {}) {
  if (busy && op !== 'stop') return;
  busy = true;
  error();
  try {
    await request({op, ...args});
    if (op === 'connect') $('usb').close();
  } catch (e) {
    $('usb').close();
    error(e.message);
  } finally {
    busy = false;
    await poll();
  }
}

function pairs(id, items, cls = '') {
  $(id).replaceChildren(...items.map(([name,value]) => {
    const cell = el('div','',cls);
    cell.append(el('span',name),el('b',value));
    return cell;
  }));
}

function table(id, values, tag = 'td') {
  $(id).replaceChildren(...values.map(row => {
    const tr = el('tr','');
    tr.append(...row.map(value => el(tag,value)));
    return tr;
  }));
}

function modeChanged() {
  const mode = $('mode').value;
  document.querySelectorAll('[data-for]').forEach(label => {
    label.hidden = !label.dataset.for.split(' ').includes(mode);
    label.querySelector('input').disabled = label.hidden;
  });
  $('currentLabel').firstElementChild.textContent = mode === 'CV' ? 'Current limit (A)' : 'Current (A)';
  render();
}

$('mode').onchange = () => { edited = true; modeChanged(); };
$('upload').onchange = async () => {
  const file = $('upload').files[0];
  profile = null;
  edited = true;
  if (!file) return render();
  loading = true;
  error();
  try {
    profile = await request(null, file);
  } catch (e) {
    $('upload').value = '';
    error(e.message);
  } finally {
    loading = false;
    render();
  }
};
$('plan').onsubmit = event => {
  event.preventDefault();
  const settings = {mode:$('mode').value};
  for (const field of document.querySelectorAll('input[type=number]:enabled')) {
    settings[field.id] = field.valueAsNumber;
  }
  if (settings.mode === 'Profile') settings.steps = profile?.steps;
  action('prepare',{settings});
};
$('demo').onclick = () => action(state.source === 'offline' ? 'demo' : 'disconnect');
$('start').onclick = () => action('start',{token:state.token});
$('clear').onclick = () => action('clear');
$('stop').onclick = () => action('stop');
$('signal').onchange = draw;
$('cancel').onclick = () => $('usb').close();
$('open').onclick = () => action('connect',{port:$('ports').value});
$('refresh').onclick = async () => {
  $('open').disabled = true;
  try {
    const list = await request({op:'ports'});
    $('ports').replaceChildren(...list.map(p => new Option(p.label,p.port)));
    if (!list.length) $('ports').add(new Option('No serial ports detected',''));
    $('open').disabled = !list.length;
  } catch (e) {
    $('usb').close();
    error(e.message);
  }
};
$('connect').onclick = () => {
  if (state.source === 'usb') return action('disconnect');
  $('usb').showModal();
  $('refresh').onclick();
};
function switchView(next) {
  view = next;
  for (const button of document.querySelectorAll('[data-view]')) {
    const active = button.dataset.view === next;
    button.setAttribute('aria-pressed',active);
    $(button.dataset.view).hidden = !active;
  }
  render();
}
for (const tab of document.querySelectorAll('[data-view]')) tab.onclick = () => switchView(tab.dataset.view);
$('inspect').onclick = () => switchView('sensors');

function setSignals(list) {
  if (list === signals) return;
  signals = list;
  $('signal').replaceChildren(...list.map(([key,name,unit]) => new Option(name+' ('+unit+')',key)));
  if (list === physical) $('signal').value = 'current_a';
  $('meters').replaceChildren(...list.slice(0,3).map(([key,name,unit]) => {
    const tile = el('article','');
    const heading = el('div','','row');
    const value = el('div','');
    const n = el('strong','—');
    n.id = 'value-'+key;
    value.append(n,el('em',unit));
    heading.append(el('h2',name),value);
    const spark = el('canvas','');
    spark.id = 'spark-'+key;
    spark.setAttribute('aria-label',name+' history');
    tile.append(heading,spark);
    return tile;
  }));
}

function plot(canvas, points, axes, end, unit) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const d = devicePixelRatio;
  canvas.width = w*d; canvas.height = h*d;
  const c = canvas.getContext('2d');
  c.scale(d,d);
  const x0 = axes ? 60 : 0, x1 = axes ? w-28 : w;
  const y0 = axes ? 12 : 4, y1 = axes ? h-26 : h;
  const values = points.map(p => p[1]).filter(Number.isFinite);
  const hi = values.length ? Math.max(...values) : 1;
  const lo = values.length ? Math.min(...values) : 0;
  const pad = Math.max(unit === 'mV' ? 1 : .01,(hi-lo)*.15);
  const ymin = Math.max(0,lo-pad);
  const ymax = hi+pad;
  const start = traceMode === 'preview' && axes ? 0 : Math.max(0,end-30);
  const x = t => x0 + (x1-x0)*(t-start)/(end-start || 1);
  const y = v => y1 - (y1-y0)*(v-ymin)/(ymax-ymin);
  if (axes) {
    c.strokeStyle = '#353539'; c.fillStyle = '#aaaab1'; c.font = '12px Consolas, monospace';
    for (let i=0;i<=4;i++) {
      const px = x0+(x1-x0)*i/4, py = y1-(y1-y0)*i/4;
      c.beginPath(); c.moveTo(x0,py); c.lineTo(x1,py); c.moveTo(px,y0); c.lineTo(px,y1); c.stroke();
      c.textAlign = 'right';
      if (values.length) c.fillText(fmt(ymin+(ymax-ymin)*i/4,unit==='mV'?0:2),x0-9,py+4);
      c.textAlign = 'center';
      c.fillText(+(start+(end-start)*i/4).toFixed(2)+'s',px,h-6);
    }
    if (!values.length) {
      c.fillStyle = '#bbbbc1';
      c.fillText(state.source==='usb'?'Waiting for sensor data':'Waiting for samples',(x0+x1)/2,h/2);
    }
  }
  if (!values.length) return;
  const gradient = c.createLinearGradient(0,y0,0,y1);
  gradient.addColorStop(0,'#ff424c55'); gradient.addColorStop(1,'#ff424c02');
  c.strokeStyle='#ff5963'; c.lineWidth=1.8; c.fillStyle=gradient;
  let first = null, last = null, prior = null;
  function finish() {
    if (first === null) return;
    c.stroke(); c.lineTo(last,y1); c.lineTo(first,y1); c.closePath(); c.fill();
    first = null;
  }
  for (const [t,v] of points) {
    if (!Number.isFinite(v) || t < start) { finish(); continue; }
    if (traceMode !== 'preview' && prior !== null && t-prior > .35) finish();
    if (first === null) { c.beginPath(); first = x(t); }
    last=x(t); prior=t; c.lineTo(last,y(v));
  }
  finish();
}

function draw() {
  if (view !== 'bench' || !signals.length) return;
  const end = Math.max(1,rows.at(-1)?.elapsed_s || 0);
  const series = key => rows.map(s => [s.elapsed_s,s[key]]);
  for (const [key,,unit] of signals.slice(0,3)) plot($('spark-'+key),series(key),false,end,unit);
  if (traceMode === 'preview') {
    const points = [];
    let t = 0;
    for (const [a,seconds] of profile.steps) {
      points.push([t,a]); t+=seconds; points.push([t,a]);
    }
    plot($('trace'),points,true,t,'A');
  } else {
    const [key,,unit] = signals.find(([k]) => k === $('signal').value);
    plot($('trace'),series(key),true,end,unit);
  }
}
new ResizeObserver(draw).observe($('trace'));
window.addEventListener('resize',draw);

function render() {
  const {source,device,reason,settings} = state;
  const usb = source === 'usb', sim = source === 'simulation';
  const active = ['armed','running'].includes(state.state);
  const last = rows.at(-1) || {};
  const raw = key => fmt(last[key],0,' mV');
  const ina = {unverified:'Detected · unverified',unavailable:'Missing or wrong ID',
    read_error:'Read error',bus_error:'Bus error',no_conversion:'No fresh conversion'}[last.ina228] || '—';
  $('link').textContent = usb ? 'USB' : sim ? 'Demo' : 'Offline';
  $('link').className = 'pill'+(sim?' warning':usb?' good':'');
  $('state').textContent = state.state;
  $('state').className = 'pill'+(state.state==='fault'?' bad':active?' good':'');
  $('file').textContent = state.count ? state.count.toLocaleString()+' samples' : 'No samples';
  $('demo').textContent = sim ? 'Exit demo' : 'Try demo';
  $('demo').disabled = usb || active;
  $('connect').disabled = sim;
  $('connect').querySelector('span').textContent = usb ? 'Disconnect' : 'Connect USB';
  $('stop').textContent = usb ? '■ End monitoring' : '■ Stop';
  $('stop').disabled = !usb && !active;
  $('control').hidden = usb;
  $('monitor').hidden = !usb;
  $('download').hidden = !state.count;
  $('download').textContent = source === 'offline' || (sim && state.state==='idle') ? '↓ Last CSV' : '↓ Export CSV';
  $('firmware').textContent = device?.firmware || 'No device';
  $('calibration').textContent = 'Calibration · '+(device?.calibration || '—');
  $('run').textContent = state.run || 'No run';
  let note = reason || 'Select the CP2102 port or try an offline simulation.';
  if (sim) note = 'Demo · Synthetic readings only. USB is disconnected.'+(reason?'  '+reason+'.':'');
  if (usb) note = reason+' · Load control locked. Ending the log cannot interrupt a passive circuit.';
  if ($('notice').textContent !== note) $('notice').textContent = note;
  $('fields').disabled = active;
  $('start').disabled = state.state !== 'armed';
  $('clear').hidden = state.state !== 'fault';
  if (active && state.run !== lastPlan && settings) {
    lastPlan = state.run;
    edited = false;
    for (const [k,v] of Object.entries(settings)) {
      if (k === 'steps') {
        profile = {steps:v,duration_s:v.reduce((s,p)=>s+p[1],0),peak_a:Math.max(...v.map(p=>p[0])),
          mah:v.reduce((s,p)=>s+p[0]*p[1]/3.6,0)};
      } else if ($(k)) $(k).value = v;
    }
    return modeChanged();
  }
  const dynamic = $('mode').value === 'Profile';
  $('arm').disabled = !sim || active || state.state==='fault' || loading || (dynamic && !profile);
  $('preview').textContent = loading ? 'Reading workbook…' : profile ?
    profile.steps.length+' steps · '+fmt(profile.duration_s,1,' s')+' · '+fmt(profile.peak_a,2,' A peak')+
    ' · '+fmt(profile.mah,2,' mAh') : 'Use current_A and duration_s on the active sheet.';
  if (view === 'sensors') {
    table('analog',pins.map(([key,label,gpio])=>[label,gpio,raw(key),
      [1,2,6,14].includes(gpio) && Number.isFinite(last[key]) ? fmt(last[key]*.0061,3,' V') : '—']));
    pairs('health',[
      ['Physical control','Locked'],['Firmware',device?.firmware || '—'],
      ['DAC /FAULT · GPIO40',last.dac_flt_n === 0?'Low · asserted':last.dac_flt_n === 1?'High':'—'],
      ['FLT_TOR · GPIO14',raw('flt_tor_mv')],['INA228 · U2',ina],
      ['U2 bus · unverified',fmt(last.vbus_v,4,' V')],['Current scale',usb?'Pending':'—'],
      ['Temperature curves',usb?'Pending':'—'],['BMS permission','Unavailable']
    ],'row kv');
    return;
  }
  if (view === 'log') {
    const keys = usb ? ['device_ms',...pins.map(p=>p[0]),'dac_flt_n','ina228','vbus_v','reason'] :
      ['elapsed_s','step','voltage_v','requested_a','current_a','peak_a','power_w','capacity_mah',
       'energy_wh','cell_c','switch_c','min_group_v','reason'];
    table('columns',[keys],'th');
    table('samples',rows.slice(-100).reverse().map(s=>keys.map(k=>
      typeof s[k] === 'number' && !Number.isInteger(s[k]) ? fmt(s[k],4) : s[k] ?? '—')));
    return;
  }
  setSignals(usb ? hardware : physical);
  for (const [key,,unit] of signals.slice(0,3)) {
    $('value-'+key).textContent = fmt(last[key],unit==='mV'?0:3);
  }
  pairs('summary',usb ? [
    ['Session',fmt(last.elapsed_s,1,' s')],['INA228',ina],['U2 bus (raw)',fmt(last.vbus_v,3,' V')],
    ['Current','Uncalibrated'],['Temperatures','Uncalibrated'],['Control','Locked']
  ] : [
    ['Mode',active ? settings.mode : $('mode').value],['Elapsed',fmt(last.elapsed_s,1,' s')],
    ['Step',last.step ?? '—'],['Requested',fmt(last.requested_a,2,' A')],
    ['Peak current',fmt(last.peak_a,2,' A')],['Min. group',fmt(last.min_group_v,3,' V')]
  ]);
  pairs('boardSummary',[
    ['INA228',ina],['Fault divider',raw('flt_tor_mv')],['Threshold divider',raw('overc_mv')],
    ['Terminal voltage','Unavailable'],['Discharge','Inhibited']
  ],'row kv');
  pairs('stats',usb ? pins.slice(5).map(([key,name])=>[name,raw(key)]) : [
    ['Discharged',fmt(last.capacity_mah,2,' mAh')],['Energy',fmt(last.energy_wh,4,' Wh')],
    ['Cell temp.',fmt(last.cell_c,1,' °C')],['Switch temp.',fmt(last.switch_c,1,' °C')]
  ]);
  const preview = !usb && dynamic && profile && (edited || !['running','complete','fault'].includes(state.state));
  traceMode = preview ? 'preview' : 'live';
  $('chartName').textContent = preview ? 'Profile preview' : usb ? 'Input trace' : 'Discharge trace';
  $('signal').hidden = !!preview;
  $('legend').textContent = preview ? 'Requested current (A)' : $('signal').selectedOptions[0].text;
  $('window').textContent = preview ? 'Full profile' : 'Last 30 s';
  draw();
}

let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const next = await request({op:'status',run:state.run,after:state.count});
    if (next.run !== state.run || next.source !== state.source || next.state==='idle') rows = [];
    rows = rows.concat(next.samples).slice(-300);
    state = next;
  } catch {
    rows = [];
    state = {source:'offline',state:'offline',reason:'Station unavailable. Physical output state unknown.',run:'',count:0};
  } finally {
    polling = false;
  }
  render();
}
modeChanged();
poll();
setInterval(poll,150);
