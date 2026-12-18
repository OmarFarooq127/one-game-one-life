"use strict";

const camera = document.querySelector("#camera-dialog");
const video = camera.querySelector("video");
const statusLine = document.querySelector("#camera-status");
const canvas = document.createElement("canvas");
const pixels = canvas.getContext("2d", {willReadFrequently: true});
let stream;
let target;
let cameraRun = 0;

camera.addEventListener("close", () => {
  cameraRun++;
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  video.srcObject = null;
  target?.focus();
});

function readFrame(run) {
  if (!camera.open || run !== cameraRun) return;
  if (video.readyState >= 2 && video.videoWidth) {
    const scale = Math.min(1, 640 / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    pixels.drawImage(video, 0, 0, canvas.width, canvas.height);
    const frame = pixels.getImageData(0, 0, canvas.width, canvas.height);
    const qr = window.jsQR(frame.data, frame.width, frame.height);
    if (qr && /^OGOL-[2-9A-HJKMNP-Z]{4}$/i.test(qr.data)) {
      target.value = qr.data.toUpperCase();
      target.dispatchEvent(new Event("change", {bubbles: true}));
      camera.close();
      if (target.form?.method === "get") target.form.requestSubmit();
      return;
    }
  }
  window.setTimeout(() => readFrame(run), 100);
}

async function openCamera(input) {
  target = input;
  camera.showModal();
  statusLine.textContent = "Starting camera…";
  const run = ++cameraRun;
  try {
    const result = await navigator.mediaDevices.getUserMedia({video: {facingMode: "environment"}, audio: false});
    if (run !== cameraRun || !camera.open) {
      result.getTracks().forEach(track => track.stop());
      return;
    }
    stream = result;
    video.srcObject = stream;
    await video.play();
    statusLine.textContent = "Hold the card QR code inside the camera view.";
    readFrame(run);
  } catch {
    statusLine.textContent = "Camera unavailable. Close this window and type the card code.";
    stream?.getTracks().forEach(track => track.stop());
  }
}

document.addEventListener("click", event => {
  const scan = event.target.closest("[data-scan]");
  if (scan) openCamera(scan.closest(".scan-field").querySelector("input"));
});

document.addEventListener("submit", event => {
  const message = event.submitter?.dataset.confirm || event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});

document.addEventListener("keydown", event => {
  if (event.key !== "Enter" || !event.target.matches("[data-card]")) return;
  const input = event.target;
  if (input.form?.method === "post") {
    event.preventDefault();
    const row = input.closest(".player-row");
    const next = row?.nextElementSibling?.querySelector("[data-card]");
    (next || row?.querySelector('[name="amount"]') || input.form.querySelector('[name="name"]') || input).focus();
  }
});

const gamePicker = document.querySelector("#game-picker");
if (gamePicker) {
  const details = document.querySelector("#match-details");
  const mode = document.querySelector("#mode");
  const rows = document.querySelector("#player-rows");
  const rowTemplate = document.querySelector("#player-row-template");
  const term = document.querySelector("#roster-search");
  const results = document.querySelector("#roster-results");

  const addPlayer = document.querySelector("#add-player");
  const choice = () => gamePicker.querySelector("input:checked")?.dataset;
  const filled = row => row.querySelector("[data-card]").value.trim() || row.querySelector('[name="amount"]').value;
  const minimum = () => Math.max(Number(choice().min), mode.value === "pvp" ? 2 : 1);

  function addRow() {
    const row = rowTemplate.content.firstElementChild.cloneNode(true);
    rows.append(row);
    return row.querySelector("[data-card]");
  }

  function updateRoster() {
    const game = choice();
    if (!game) return;
    while (rows.children.length < minimum()) addRow();
    const playerCount = [...rows.querySelectorAll("[data-card]")].filter(input => input.value.trim()).length;
    document.querySelector("#roster-count").textContent = `${playerCount} added · ${minimum()}–${game.max} players`;
    addPlayer.disabled = rows.children.length >= Number(game.max);
    [...rows.children].forEach((row, index) => {
      row.querySelector(".player-slot").textContent = `Player ${index + 1}`;
      row.querySelector('[name="amount"]').placeholder = game.fee;
      row.querySelector("[data-remove-player]").hidden = rows.children.length <= minimum() && !filled(row);
    });
  }

  function updateGame() {
    const game = choice();
    details.hidden = !game;
    if (!game) return;
    for (const option of mode.options) option.disabled = game[option.value] !== "1";
    if (mode.selectedOptions[0]?.disabled) mode.value = [...mode.options].find(option => !option.disabled)?.value || "";
    document.querySelector("#match-limits").textContent = `Default fee PKR ${game.fee} per player`;
    for (const row of [...rows.children].reverse()) {
      if (rows.children.length <= minimum()) break;
      if (!filled(row)) row.remove();
    }
    updateRoster();
  }

  async function findPlayers() {
    if (!term.value.trim()) return;
    results.textContent = "Searching…";
    try {
      const response = await fetch(`/players/search.json?q=${encodeURIComponent(term.value)}`);
      const players = await response.json();
      results.textContent = players.length ? "" : "No matching cards.";
      for (const player of players) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = `${player.name} · ${player.code}`;
        button.addEventListener("click", () => {
          const fields = [...rows.querySelectorAll("[data-card]")];
          const normalize = code => code.toUpperCase().trim().replace(/^OGOL-/, "");
          if (fields.some(field => normalize(field.value) === normalize(player.code))) {
            results.textContent = "That player is already on the roster.";
            return;
          }
          const free = fields.find(item => !item.value.trim());
          if (!free && addPlayer.disabled) {
            results.textContent = "This game has reached its player limit.";
            return;
          }
          const field = free || addRow();
          field.value = player.code;
          field.closest(".player-row").querySelector(".player-name").textContent = player.name;
          updateRoster();
          field.dispatchEvent(new Event("change", {bubbles: true}));
          field.focus();
          results.textContent = "";
        });
        results.append(button);
      }
    } catch {
      results.textContent = "Search unavailable. Enter the card code directly.";
    }
  }

  gamePicker.addEventListener("change", updateGame);
  mode.addEventListener("change", updateGame);
  addPlayer.addEventListener("click", () => {
    addRow().focus();
    updateRoster();
  });
  document.querySelector("#find-roster").addEventListener("click", findPlayers);
  term.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      event.preventDefault();
      findPlayers();
    }
  });
  rows.addEventListener("input", event => {
    if (event.target.matches("[data-card]")) {
      const row = event.target.closest(".player-row");
      row.querySelector(".player-name").textContent = "";
      row.querySelector(".player-message").hidden = true;
    }
    updateRoster();
  });
  rows.addEventListener("change", async event => {
    const input = event.target;
    if (!input.matches("[data-card]")) return;
    const row = input.closest(".player-row");
    const name = row.querySelector(".player-name");
    const message = row.querySelector(".player-message");
    message.hidden = true;
    const code = input.value.trim();
    updateRoster();
    if (!code) {
      name.textContent = "";
      return;
    }
    try {
      const response = await fetch(`/players/check-in.json?code=${encodeURIComponent(code)}`);
      const result = await response.json();
      if (input.value.trim() !== code) return;
      name.textContent = result.name || "";
      if (result.error) {
        message.textContent = result.error;
        message.hidden = false;
      } else if (result.url) {
        const prompt = document.createElement("a");
        prompt.href = result.url;
        prompt.target = "_blank";
        prompt.rel = "noopener";
        prompt.textContent = "Friday return bonus available";
        message.replaceChildren(prompt);
        message.hidden = false;
      }
    } catch {
      // The card remains usable if lookup is unavailable.
    }
  });
  rows.addEventListener("click", event => {
    const button = event.target.closest("[data-remove-player]");
    if (button) {
      button.closest(".player-row").remove();
      updateRoster();
      (rows.querySelector("[data-card]") || addPlayer).focus();
    }
  });
  updateGame();
}

document.querySelectorAll("select[name=outcome]").forEach(select => {
  function syncWinners() {
    for (const checkbox of select.form.querySelectorAll("[name=winner]")) {
      checkbox.disabled = select.value !== "winners";
    }
  }
  select.addEventListener("change", syncWinners);
  syncWinners();
});


const rentalPicker = document.querySelector("#rental-picker");
if (rentalPicker) {
  const form = rentalPicker.closest("form");
  const amount = form.elements.amount;
  const item = form.querySelector("[data-custom-item]");
  function updateRental() {
    const itemChoice = rentalPicker.querySelector("input:checked");
    const custom = itemChoice?.value === "custom";
    item.hidden = !custom;
    item.querySelector("input").required = custom;
    amount.required = custom;
    amount.placeholder = custom ? "" : itemChoice?.dataset.fee || "";
  }
  rentalPicker.addEventListener("change", updateRental);
  updateRental();
}

const newItemType = document.querySelector("#new-item-type");
if (newItemType) {
  const matchFields = newItemType.form.querySelector("[data-match-fields]");
  function updateItemType() {
    const rental = newItemType.value === "rental";
    matchFields.hidden = rental;
    matchFields.disabled = rental;
  }
  newItemType.addEventListener("change", updateItemType);
  updateItemType();
}
