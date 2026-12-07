// 랜딩 히어로 애니메이션: 차트 드래그 → 프롬프트 → 광고 사진 생성 → 인스타그램 게시 흐름을
// 달마다 한 번씩(17초) 보여 주고, 두 달(34초)을 끝없이 반복합니다.

const ASSET_DIR = './assets/hero/';
const CYCLE_MS = 17000;
const TYPE_START_MS = 2600;
const TYPE_END_MS = 5800;
const TYPE_MS_PER_CHAR = 45;
const LIKES_START_MS = 12400;
const LIKES_END_MS = 14600;
const LIKES_TOTAL = 128;
const TILE_STAGGER_MS = 150;

// 매달 차트·광고 사진·문구를 바꿀 때는 이 배열만 고칩니다.
const CYCLES = [
  {
    chart: 'chart-dec',
    ads: ['ad-dec-1', 'ad-dec-2', 'ad-dec-3', 'ad-dec-4'],
    chip: '12월 이달의 아트',
    prompt: '12월 연말 시즌 인스타 광고 만들어줘',
    caption: '12월 이달의 아트 오픈 · 연말 예약 받아요',
    label: '12월 한정',
  },
  {
    chart: 'chart-jan',
    ads: ['ad-jan-1', 'ad-jan-2', 'ad-jan-3', 'ad-jan-4'],
    chip: '1월 이달의 아트',
    prompt: '1월 레드 컬렉션 신년 이벤트 광고 만들어줘',
    caption: '1월 레드 컬렉션 오픈 · 신년 예약 받아요',
    label: '1월 한정',
  },
];

const stage = document.querySelector('.hero-stage');
const card = stage.querySelector('.flow-card');
const post = stage.querySelector('.post-card');
const slot = stage.querySelector('.hero-card-slot');
const cursor = stage.querySelector('.hero-cursor');
const tiles = [...stage.querySelectorAll('.hero-tile')];
const promptText = stage.querySelector('.flow-prompt-text');
const likes = stage.querySelector('.post-like-count');
const likeIcon = stage.querySelector('.post-like');
const postTrack = stage.querySelector('.post-track');
const postDots = [...stage.querySelectorAll('.post-dots i')];
const generateButton = stage.querySelector('.flow-generate');
const publishButton = stage.querySelector('.flow-publish');

function setPicture(picture, name) {
  picture.querySelector('source').srcset = `${ASSET_DIR}${name}.webp`;
  picture.querySelector('img').src = `${ASSET_DIR}${name}.jpg`;
}

function loadCycle(cycle) {
  setPicture(stage.querySelector('.flow-thumb'), cycle.chart);
  setPicture(cursor.querySelector('.hero-cursor-chart'), cycle.chart);
  tiles.forEach((tile, i) => setPicture(tile.querySelector('picture'), cycle.ads[i]));
  post.querySelectorAll('.post-track picture').forEach((picture, i) => setPicture(picture, cycle.ads[i]));
  stage.querySelector('.flow-chip').textContent = cycle.chip;
  stage.querySelector('.tile-label').textContent = cycle.label;
  post.querySelector('.post-caption-text').textContent = cycle.caption;
}

function preload(cycle) {
  const names = [cycle.chart, ...cycle.ads];
  return Promise.allSettled(names.map((name) => {
    const image = new Image();
    image.src = `${ASSET_DIR}${name}.webp`;
    return image.decode();
  }));
}

function centerOf(element) {
  const box = stage.getBoundingClientRect();
  const rect = element.getBoundingClientRect();
  return { x: rect.left - box.left + rect.width / 2, y: rect.top - box.top + rect.height / 2 };
}

function moveCursor(x, y, ms) {
  cursor.style.transitionDuration = `${ms}ms, .3s`;
  cursor.style.transform = `translate(${x}px, ${y}px)`;
}

function moveCursorTo(element, ms) {
  const { x, y } = centerOf(element);
  moveCursor(x, y, ms);
}

function press(element) {
  element.classList.add('is-pressed');
  cursor.classList.add('is-pressed');
  setTimeout(() => {
    element.classList.remove('is-pressed');
    cursor.classList.remove('is-pressed');
  }, 200);
}

function showIdleCard() {
  card.dataset.state = 'idle';
  promptText.textContent = '';
  post.classList.remove('is-done');
}

// 프레임 지연으로 마지막 이벤트를 건너뛰어도 다음 장면은 idle 상태에서 시작합니다.
function resetScene(cycle) {
  stage.classList.add('is-instant');
  showIdleCard();
  tiles.forEach((tile) => tile.classList.remove('is-in', 'is-collected'));
  cursor.classList.remove('is-visible', 'is-dragging');
  moveCursor(-140, centerOf(stage.querySelector('.flow-drop')).y, 0);
  loadCycle(cycle);
  likes.textContent = '0';
  likeIcon.classList.remove('is-liked');
  showSlide(0);
  requestAnimationFrame(() => stage.classList.remove('is-instant'));
}

// 게시물 사진을 옆으로 넘기고, 아래 점 표시도 같이 옮깁니다.
function showSlide(index) {
  postTrack.style.transform = `translateX(${-100 * index}%)`;
  postDots.forEach((dot, i) => dot.classList.toggle('is-current', i === index));
}

function collectTiles() {
  const target = centerOf(slot);
  tiles.forEach((tile) => {
    const from = centerOf(tile);
    tile.style.setProperty('--to-x', `${target.x - from.x}px`);
    tile.style.setProperty('--to-y', `${target.y - from.y}px`);
    tile.classList.add('is-collected');
  });
}

const EVENTS = [
  [0, resetScene],
  [300, () => cursor.classList.add('is-visible', 'is-dragging')],
  [600, () => moveCursorTo(stage.querySelector('.flow-drop'), 1600)],
  [2200, () => { card.dataset.state = 'dropped'; cursor.classList.remove('is-dragging'); }],
  [2500, () => moveCursorTo(generateButton, 800)],
  [TYPE_START_MS, () => { card.dataset.state = 'typing'; }],
  [TYPE_END_MS, () => press(generateButton)],
  [6000, () => { card.dataset.state = 'loading'; }],
  [7400, () => tiles.forEach((tile, i) => setTimeout(() => tile.classList.add('is-in'), [0, 2, 1, 3][i] * TILE_STAGGER_MS))],
  [9200, () => { card.dataset.state = 'done'; }],
  [9500, () => moveCursorTo(publishButton, 800)],
  [10400, () => press(publishButton)],
  [10900, () => { collectTiles(); card.dataset.state = 'posted'; cursor.classList.remove('is-visible'); }],
  [LIKES_START_MS, () => likeIcon.classList.add('is-liked')],
  [12600, () => post.classList.add('is-done')],
  [13300, () => showSlide(1)],
  [14200, () => showSlide(2)],
  [15100, () => showSlide(3)],
  [16300, showIdleCard],
];

// 매 프레임 시간에 따라 바뀌는 글자(프롬프트 타이핑, 좋아요 수)를 그립니다.
function drawText(cycle, ms) {
  if (ms >= TYPE_START_MS && ms < TYPE_END_MS) {
    const chars = Math.floor((ms - TYPE_START_MS) / TYPE_MS_PER_CHAR);
    promptText.textContent = cycle.prompt.slice(0, chars);
  }
  if (ms >= LIKES_START_MS && ms < 16300) {
    const progress = Math.min(1, (ms - LIKES_START_MS) / (LIKES_END_MS - LIKES_START_MS));
    likes.textContent = String(Math.round(LIKES_TOTAL * (1 - (1 - progress) ** 3)));
  }
}

let elapsed = 0;
let cycleIndex = 0;
let nextEvent = 0;
let lastFrame = null;
let playing = false;

function frame(now) {
  if (!playing) return;
  if (lastFrame !== null) elapsed += now - lastFrame;
  lastFrame = now;
  if (elapsed >= CYCLE_MS) {
    elapsed -= CYCLE_MS;
    cycleIndex = (cycleIndex + 1) % CYCLES.length;
    nextEvent = 0;
  }
  const cycle = CYCLES[cycleIndex];
  while (nextEvent < EVENTS.length && elapsed >= EVENTS[nextEvent][0]) {
    EVENTS[nextEvent][1](cycle);
    nextEvent += 1;
  }
  drawText(cycle, elapsed);
  requestAnimationFrame(frame);
}

// 히어로가 화면 밖에 있거나 탭이 숨겨지면 멈추고, 다시 보이면 이어서 재생합니다.
let inView = false;
function updatePlaying() {
  const shouldPlay = inView && !document.hidden;
  if (shouldPlay === playing) return;
  playing = shouldPlay;
  lastFrame = null;
  if (playing) requestAnimationFrame(frame);
}

function showStill() {
  loadCycle(CYCLES[0]);
  card.dataset.state = 'done';
  promptText.textContent = CYCLES[0].prompt;
  tiles.forEach((tile) => tile.classList.add('is-in'));
}

await preload(CYCLES[0]);
if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
  showStill();
} else {
  loadCycle(CYCLES[0]);
  CYCLES.slice(1).forEach(preload);
  new IntersectionObserver(([entry]) => {
    inView = entry.isIntersecting;
    updatePlaying();
  }).observe(stage);
  document.addEventListener('visibilitychange', updatePlaying);
}
