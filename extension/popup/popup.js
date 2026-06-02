document.addEventListener("DOMContentLoaded", async () => {
  const urlEl = document.getElementById("current-url");
  const notesEl = document.getElementById("notes");
  const btn = document.getElementById("radar-btn");

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  urlEl.textContent = tab?.url || "URL introuvable";

  btn.addEventListener("click", () => {
    const base = "http://localhost:8000/analyze";
    const urlParam = encodeURIComponent(tab?.url || "");
    const notesParam = encodeURIComponent(notesEl.value || "");
    chrome.tabs.create({ url: `${base}?url=${urlParam}&notes=${notesParam}` });
  });
});
