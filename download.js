// On Windows, the download buttons go straight to the newest zip. Anywhere else, or if GitHub
// doesn't answer, they keep going to the page of the latest release.
if (/Windows NT/.test(navigator.userAgent)) {
  fetch("https://api.github.com/repos/jiims/forge-master-companion/releases/latest")
    .then((answer) => (answer.ok ? answer.json() : Promise.reject(answer.status)))
    .then((release) => {
      const zip = release.assets.find((asset) => asset.name.endsWith("-windows.zip"));
      if (!zip) return;
      for (const link of document.querySelectorAll("[data-download]")) link.href = zip.browser_download_url;
    })
    .catch(() => {});
}
