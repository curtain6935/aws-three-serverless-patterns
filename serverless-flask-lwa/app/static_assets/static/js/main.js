document.addEventListener("DOMContentLoaded", () => {
    const fetchBtn = document.getElementById("fetchStatusBtn");
    const output = document.getElementById("apiOutput");

    if (fetchBtn && output) {
        fetchBtn.addEventListener("click", async () => {
            output.textContent = "Fetching /api/status from Lambda...";
            try {
                const startTime = performance.now();
                const res = await fetch("/api/status");
                const endTime = performance.now();
                const duration = Math.round(endTime - startTime);

                if (!res.ok) {
                    throw new Error(`HTTP ${res.status} ${res.statusText}`);
                }
                const data = await res.json();
                output.textContent = JSON.stringify({
                    _roundtrip_ms: duration,
                    ...data
                }, null, 2);
            } catch (err) {
                output.textContent = `Error: ${err.message}`;
            }
        });
    }
});
