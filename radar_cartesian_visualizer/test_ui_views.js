const fs = require('fs');
const path = require('path');

function testHtmlFile(filePath) {
  console.log(`\n=== Testing ${filePath} ===`);
  const html = fs.readFileSync(filePath, 'utf8');
  const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
  if (!scriptMatch) {
    console.error('No <script> tag found!');
    return false;
  }
  const script = scriptMatch[1];

  const elements = {};
  function getEl(id) {
    if (!elements[id]) {
      elements[id] = {
        id,
        clientWidth: 800,
        clientHeight: 600,
        width: 800,
        height: 600,
        style: {},
        classList: {
          add: function(cls) { this[cls] = true; },
          remove: function(cls) { delete this[cls]; },
          contains: function(cls) { return !!this[cls]; }
        },
        textContent: '',
        innerHTML: '',
        appendChild: function() {},
        append: function() {},
        replaceChildren: function() {},
        setAttribute: function() {},
        closest: function() { return { getBoundingClientRect: () => ({ left: 0, top: 0 }) }; },
        getBoundingClientRect: function() { return { left: 0, top: 0, width: 800, height: 600 }; },
        toDataURL: function() { return 'data:image/png;base64,mock'; },
        getContext: function(type) {
          if (type === '2d') {
            return {
              clearRect: () => {},
              beginPath: () => {},
              arc: () => {},
              stroke: () => {},
              fillText: () => {},
              moveTo: () => {},
              lineTo: () => {},
              closePath: () => {},
              fill: () => {},
              createRadialGradient: () => ({ addColorStop: () => {} }),
              strokeRect: () => {},
              fillRect: () => {},
              setTransform: () => {},
              drawImage: () => {}
            };
          }
          if (type === 'webgl' || type === 'experimental-webgl') {
            return {
              viewport: () => {},
              clearColor: () => {},
              clear: () => {},
              enable: () => {},
              blendFunc: () => {},
              createShader: () => ({}),
              shaderSource: () => {},
              compileShader: () => {},
              getShaderParameter: () => true,
              createProgram: () => ({}),
              attachShader: () => {},
              linkProgram: () => {},
              getProgramParameter: () => true,
              useProgram: () => {},
              createBuffer: () => ({}),
              bindBuffer: () => {},
              bufferData: () => {},
              uniformMatrix4fv: () => {},
              getUniformLocation: () => ({}),
              getAttribLocation: () => 0,
              enableVertexAttribArray: () => {},
              vertexAttribPointer: () => {},
              drawArrays: () => {},
              COLOR_BUFFER_BIT: 16384,
              DEPTH_BUFFER_BIT: 256,
              DEPTH_TEST: 2929,
              BLEND: 3042,
              SRC_ALPHA: 770,
              ONE_MINUS_SRC_ALPHA: 771,
              LINES: 1,
              POINTS: 0,
              ARRAY_BUFFER: 34962,
              DYNAMIC_DRAW: 35048,
              FLOAT: 5126,
              VERTEX_SHADER: 35633,
              FRAGMENT_SHADER: 35632
            };
          }
          return null;
        },
        addEventListener: () => {}
      };
    }
    return elements[id];
  }

  const tabs = Array.from({length: 7}, (_, i) => getEl(`t${i}`));
  const panes = ['dual', 'bev', '3d', 'elev', 'doppler', 'plasma', 'adc'].map(v => getEl(`pane-${v}`));

  const window = {
    location: { protocol: 'http:', host: 'localhost:8080' },
    addEventListener: () => {}
  };
  const document = {
    getElementById: (id) => getEl(id),
    querySelectorAll: (sel) => {
      if (sel === '.view-tab') return tabs;
      if (sel === '.view-pane') return panes;
      if (sel === '.mode-btn') return [getEl('m1'), getEl('m2')];
      return [];
    },
    createElement: (tag) => {
      if (tag === 'canvas') return getEl('offscreenCanvas');
      return {
        download: '',
        href: '',
        click: () => {}
      };
    }
  };
  const performance = { now: () => Date.now() };
  let rafCount = 0;
  const requestAnimationFrame = (cb) => {
    if (rafCount < 2) {
      rafCount++;
      cb();
    }
  };
  const WebSocket = function() {
    this.send = () => {};
    this.readyState = 1;
  };
  WebSocket.OPEN = 1;

  try {
    eval(fs.readFileSync(path.join(path.dirname(filePath), 'range_sweep.js'), 'utf8') + '\n' + script);
  } catch (e) {
    console.error('Eval error:', e);
    return false;
  }

  const sampleFrame = {
    frame_idx: 1,
    points: [
      { id: 0, x: -3.0, y: 64.0, z: 0.5, vel: -14.0, range: 64.0, azimuth: -2.6, elevation: 0.3, is_valid: true, issues: [] },
      { id: 1, x: 2.0, y: 30.0, z: 0.0, vel: 5.0, range: 30.0, azimuth: 3.8, elevation: 0.0, is_valid: true, issues: [] }
    ],
    clusters: [
      { cluster_id: 1, class: 'Vehicle', point_count: 1, centroid: {x: -3.0, y: 64.0, z: 0.5}, bbox: {min_x: -3.5, max_x: -2.5, min_y: 63.0, max_y: 65.0, min_z: 0.0, max_z: 1.0, dx: 1.0, dy: 2.0, dz: 1.0}, avg_velocity: -14.0, range: 64.0, point_ids: [0] }
    ],
    analytics: { min_range: 30.0, max_range: 64.0, avg_range: 47.0, valid_ratio: 100, cluster_count: 1, min_vel: -14.0, max_vel: 5.0 }
  };

  let allPassed = true;
  for (const v of ['dual', 'bev', '3d', 'elev', 'doppler']) {
    try {
      switchView(v);
      console.log(`  switchView('${v}'): PASS`);
    } catch (e) {
      console.error(`  switchView('${v}'): FAIL ->`, e.message);
      allPassed = false;
    }
  }

  // Test status message handling
  try {
    handleServerMessage({ type: 'status', mode: 'sim' });
    if (window.state.mode !== 'sim') throw new Error(`state.mode should be 'sim', got '${window.state.mode}'`);
    console.log('  handleServerMessage(status: sim): PASS');
  } catch (e) {
    console.error('  handleServerMessage(status: sim): FAIL ->', e.message);
    allPassed = false;
  }

  try {
    handleServerMessage({type: 'plasma', data: {version: 1, bytes: 48, sequence: 2, frame: 3,
      subframe_index: 0, subframes: 1, timestamp_us: '123', producer_drops: 0,
      sections: 0, center_khz: 79000000, dsp_cycles: 12345, flags: 1}});
    handleServerMessage({type: 'adc', data: {series: 1, frame: 1, time_s: 0, period_s: 0.033333,
      chirps: 48, received_chirps: 48, missing_chirps: 0, max_range_m: 2.957,
      range_step_m: 0.041, dbfs: [-50, -20]}});
    toggleRangePause();
    if (getEl('btnRangePause').textContent !== 'Resume sweep') throw new Error('Pause did not freeze sweep');
    toggleRangePause();
    console.log('  plasma, ADC and pause: PASS');
  } catch (e) {
    console.error('  plasma, ADC and pause: FAIL ->', e.message);
    allPassed = false;
  }

  // Test frame ingestion
  try {
    processIncomingFrame(sampleFrame);
    console.log('  processIncomingFrame(sampleFrame): PASS');
  } catch (e) {
    console.error('  processIncomingFrame(sampleFrame): FAIL ->', e.message);
    allPassed = false;
  }

  // Test edge case: frame with zero points / missing points
  try {
    processIncomingFrame({ frame_idx: 2, points: [], clusters: [], analytics: {} });
    console.log('  processIncomingFrame(emptyPoints): PASS');
  } catch (e) {
    console.error('  processIncomingFrame(emptyPoints): FAIL ->', e.message);
    allPassed = false;
  }

  // Test selection and snapshot
  try {
    selectPoint(0);
    saveSnapshot();
    console.log('  selectPoint & saveSnapshot: PASS');
  } catch (e) {
    console.error('  selectPoint & saveSnapshot: FAIL ->', e.message);
    allPassed = false;
  }

  // Test animation loop
  try {
    animLoop();
    console.log('  animLoop(): PASS');
  } catch (e) {
    console.error('  animLoop(): FAIL ->', e.message);
    allPassed = false;
  }

  return allPassed;
}

let ok = testHtmlFile(path.join(__dirname, 'visualizer_ui.html'));
if (!ok) process.exit(1);
console.log('ALL HEADLESS UI TESTS PASSED FOR STANDALONE UI!');
