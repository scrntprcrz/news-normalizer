const statusElement = document.querySelector("#status");
const resultElement = document.querySelector("#result");
const apiKeyElement = document.querySelector("#api-key");

function sendMessage(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      if (chrome.runtime.lastError) reject(new Error(chrome.runtime.lastError.message));
      else if (response && response.error) reject(new Error(response.error));
      else resolve(response);
    });
  });
}

async function refresh() {
  try {
    const state = await sendMessage({ type: "getState" });
    statusElement.textContent = `${state.enabled ? "Activo" : "Detenido"} · ${state.lastMessage}`;
  } catch (error) {
    statusElement.textContent = error.message;
  }
}

async function changeEnabled(enabled) {
  try {
    await sendMessage({ type: "setEnabled", enabled, apiKey: apiKeyElement.value });
    await refresh();
  } catch (error) {
    statusElement.textContent = error.message;
  }
}

document.querySelector("#start").addEventListener("click", () => changeEnabled(true));
document.querySelector("#stop").addEventListener("click", () => changeEnabled(false));
document.querySelector("#manual").addEventListener("click", async () => {
  statusElement.textContent = "Procesando pestaña...";
  try {
    const response = await sendMessage({ type: "extractActive" });
    resultElement.textContent = JSON.stringify(response.result, null, 2);
    await refresh();
  } catch (error) {
    statusElement.textContent = error.message;
  }
});

chrome.storage.local.get(["apiKey"], (saved) => {
  apiKeyElement.value = saved.apiKey || "";
  refresh();
});

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "stateChanged") refresh();
});
