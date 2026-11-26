// Load-test profiles. A profile is a k6 options object; the exec functions they name live in load.js.

// SMOKE - two VUs for 20s. A sanity run of the whole pipeline before a real profile.
const smoke = {
  vus: 2,
  duration: '20s',
};

// AGGRESSIVE LOAD TEST - Tests system under heavy concurrent load
const aggressive = {
  stages: [
    { duration: '1m', target: 50 },
    { duration: '2m', target: 100 },
    { duration: '3m', target: 200 },
    { duration: '5m', target: 200 },
    { duration: '2m', target: 300 },
    { duration: '3m', target: 300 },
    { duration: '1m', target: 0 },
  ],
  thresholds: {
    http_req_duration: ['p(95)<3000', 'p(99)<5000'],
    login_failures: ['rate<0.05'],
    http_req_failed: ['rate<0.01'],
  },
};

// SPIKE TEST - Tests how system handles sudden traffic spikes
const spike = {
  stages: [
    { duration: '30s', target: 50 },   // Normal load
    { duration: '10s', target: 500 },  // Sudden spike!
    { duration: '2m', target: 500 },   // Hold spike
    { duration: '30s', target: 50 },   // Back to normal
    { duration: '1m', target: 50 },    // Stay normal
    { duration: '30s', target: 0 },    // Ramp down
  ],
  thresholds: {
    http_req_duration: ['p(95)<5000'], // More lenient during spike
    login_failures: ['rate<0.10'],     // Allow more failures during spike
  },
};

// LOGIN TEST - single-user auth sanity check before full load
const login_test = {
  scenarios: {
    login_only: {
      executor: 'constant-vus',
      vus: 1,
      duration: '5m',
      exec: 'loginSanityCheck',
    },
  },
  thresholds: {
    login_failures: ['rate<0.01'],     // near-zero allowed
    login_errors: ['count<3'],         // sanity cap
  },
};

// PAGE SPEED TEST - low, steady concurrency to measure clean per-page render latency.
// Not a load test; keeps VUs well inside the linear regime so latency reflects the
// page, not server contention. Uses the dedicated pageSpeedCheck exec.
const page_speed = {
  scenarios: {
    page_speed: {
      // One long-lived iteration per VU. k6 resets the cookie jar between
      // iterations, so the authenticated session only survives WITHIN a single
      // iteration - the exec logs in once, then loops the pages for the run's
      // duration inside that one iteration. 5 VUs fits a 5-logins/min/IP
      // rate limit at startup.
      // PAGE_SPEED_VUS overrides the pool size. Drop it to 1 when the pool holds a
      // SINGLE account: extra VUs would then share one Laravel session and contend
      // on the session lock, measuring contention, not page speed.
      executor: 'per-vu-iterations',
      vus: parseInt(__ENV.PAGE_SPEED_VUS, 10) || 5,
      iterations: 1,
      maxDuration: '40m',
      exec: 'pageSpeedCheck',
    },
  },
  thresholds: {
    // Count only TERMINAL login failures. Transient startup throttling is expected
    // and self-heals via the retry loop, so login_failures (per-attempt) would
    // false-trip; login_errors is only incremented when a VU exhausts its retries.
    login_errors: ['count<2'],
  },
};

// STRESS TEST - Push system to breaking point
const limit_pushed = {
  stages: [
    { duration: '2m', target: 100 },   // Ramp up to 100
    { duration: '3m', target: 300 },   // Ramp up to 300
    { duration: '3m', target: 500 },   // Ramp up to 500
    { duration: '5m', target: 1000 },  // Ramp up to 1000!
    { duration: '5m', target: 1000 },  // Hold at 1000
    { duration: '2m', target: 0 },     // Ramp down
  ],
  thresholds: {
    // No hard thresholds - we want to see where it breaks
  },
};

export const profiles = { smoke, aggressive, spike, limit_pushed, login_test, page_speed };
