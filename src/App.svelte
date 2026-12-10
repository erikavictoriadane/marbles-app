<script lang="ts">
  import { invoke } from "@tauri-apps/api/core";

  interface HealthResponse {
    status: string;
    service: string;
  }

  type ConnectionStatus = "connecting" | "connected" | "error";
  type Screen = "start" | "workspace";

  let screen = $state<Screen>("start");
  let isExiting = $state(false);
  let status = $state<ConnectionStatus>("connecting");
  let port = $state<number | null>(null);
  let health = $state<HealthResponse | null>(null);
  let errorMessage = $state<string | null>(null);
  let lastChecked = $state<string | null>(null);

  async function checkBackendHealth() {
    status = "connecting";
    errorMessage = null;

    try {
      const backendPort = await invoke<number>("get_backend_port");
      port = backendPort;

      const response = await fetch(`http://127.0.0.1:${backendPort}/health`);
      if (!response.ok) {
        throw new Error(`Health check failed with HTTP ${response.status}`);
      }

      const data = (await response.json()) as HealthResponse;
      health = data;
      status = data.status === "ok" ? "connected" : "error";
      lastChecked = new Date().toLocaleTimeString();
    } catch (err) {
      status = "error";
      health = null;
      errorMessage =
        err instanceof Error ? err.message : typeof err === "string" ? err : "Unknown error";
    }
  }

  async function handleExit() {
    isExiting = true;
    errorMessage = null;

    try {
      await invoke("exit_app");
    } catch (err) {
      isExiting = false;
      errorMessage =
        err instanceof Error ? err.message : typeof err === "string" ? err : "Failed to exit app";
    }
  }

  $effect(() => {
    void checkBackendHealth();
  });

  const statusConfig = $derived.by(() => {
    switch (status) {
      case "connected":
        return {
          label: "SIDECAR AWAKE",
          stampClass: "border-[#1E6B63] bg-[#E3F4F1] text-[#1E6B63]",
          dotClass: "bg-[#2A8C82]",
        };
      case "error":
        return {
          label: "SIDECAR ASLEEP",
          stampClass: "border-[#9E2A1C] bg-[#FDE8E5] text-[#9E2A1C]",
          dotClass: "bg-[#E05A47]",
        };
      default:
        return {
          label: "WAKING SIDECAR...",
          stampClass: "border-[#8A5A00] bg-[#FDF3D7] text-[#8A5A00]",
          dotClass: "bg-[#F4B942] animate-pulse",
        };
    }
  });
</script>

<main class="paper-bg flex min-h-screen items-center justify-center p-6 text-[#1F1A17]">
  {#if screen === "start"}
    <section class="ink-card w-full max-w-lg p-3">
      <div class="border border-dashed border-[#CBBBA0] p-7 text-center">
        <!-- Vintage Cat's-Eye Marble Trio -->
        <div class="mb-4 flex justify-center">
          <svg
            width="108"
            height="36"
            viewBox="0 0 108 36"
            fill="none"
            aria-hidden="true"
            class="overflow-visible"
          >
            <!-- Teal Marble -->
            <g transform="translate(18, 18)">
              <circle cx="0" cy="0" r="14" fill="#2A8C82" stroke="#1F1A17" stroke-width="2" />
              <path
                d="M-7 -6 C-1 -1, 2 4, 7 7"
                stroke="#AEE4DD"
                stroke-width="2.5"
                stroke-linecap="round"
              />
              <path
                d="M-6 5 C-1 2, 3 -3, 6 -7"
                stroke="#185952"
                stroke-width="2"
                stroke-linecap="round"
              />
              <circle cx="-5" cy="-6" r="2.2" fill="#FFFDF8" />
            </g>
            <!-- Marigold Marble -->
            <g transform="translate(54, 15)">
              <circle cx="0" cy="0" r="15" fill="#F4B942" stroke="#1F1A17" stroke-width="2" />
              <path
                d="M-8 -4 C-2 -8, 4 6, 8 4"
                stroke="#FFF3C4"
                stroke-width="2.5"
                stroke-linecap="round"
              />
              <path
                d="M-5 8 C-2 1, 2 -2, 6 -8"
                stroke="#B8760A"
                stroke-width="2"
                stroke-linecap="round"
              />
              <circle cx="-5.5" cy="-6" r="2.4" fill="#FFFDF8" />
            </g>
            <!-- Terracotta Marble -->
            <g transform="translate(90, 19)">
              <circle cx="0" cy="0" r="13.5" fill="#E05A47" stroke="#1F1A17" stroke-width="2" />
              <path
                d="M-6 -6 C0 -2, 1 4, 6 6"
                stroke="#FFD1C9"
                stroke-width="2.5"
                stroke-linecap="round"
              />
              <path
                d="M-6 4 C-1 2, 3 -3, 5 -7"
                stroke="#8F281A"
                stroke-width="2"
                stroke-linecap="round"
              />
              <circle cx="-4.5" cy="-5.5" r="2" fill="#FFFDF8" />
            </g>
          </svg>
        </div>

        <p class="font-typewriter text-[11px] font-bold tracking-[0.22em] text-[#6E6254] uppercase">
          Lead Reassignment Application
        </p>

        <h1 class="font-display mt-2 text-5xl font-bold tracking-wide text-[#1F1A17]">
          MARBLES
        </h1>

        <p class="font-display mt-3 text-sm italic text-[#5C5044]">
          “Written so that people can stop losing their marbles over this process.”
        </p>

        <div class="my-6 border-t border-dashed border-[#CBBBA0]"></div>

        <div class="grid grid-cols-2 gap-4">
          <button
            type="button"
            onclick={() => (screen = "workspace")}
            class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-5 py-3 text-sm font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762]"
          >
            Begin
          </button>

          <button
            type="button"
            onclick={handleExit}
            disabled={isExiting}
            class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-5 py-3 text-sm font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FDE8E5] hover:text-[#9E2A1C] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isExiting ? "Exiting..." : "Exit"}
          </button>
        </div>

        <div class="mt-6 flex items-center justify-between border-t border-dashed border-[#D8CCB8] pt-4 text-left">
          <span class="font-typewriter text-[11px] tracking-wider text-[#6E6254] uppercase">
            Engine Check
          </span>

          <span
            class={`font-typewriter inline-flex -rotate-1 items-center gap-2 border-2 px-2.5 py-0.5 text-[11px] font-bold tracking-wider uppercase ${statusConfig.stampClass}`}
          >
            <span class={`h-2 w-2 border border-[#1F1A17] ${statusConfig.dotClass}`}></span>
            {statusConfig.label}
          </span>
        </div>

        {#if errorMessage}
          <div class="mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-left text-xs text-[#9E2A1C]">
            <p class="font-typewriter font-bold uppercase">Notice</p>
            <p class="font-typewriter mt-1 break-words">{errorMessage}</p>
          </div>
        {/if}
      </div>
    </section>
  {:else}
    <section class="ink-card w-full max-w-lg p-3">
      <div class="border border-dashed border-[#CBBBA0] p-6">
        <div class="flex items-start justify-between gap-4 border-b-2 border-[#1F1A17] pb-4">
          <div class="flex items-center gap-3">
            <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true">
              <circle cx="16" cy="16" r="13" fill="#2A8C82" stroke="#1F1A17" stroke-width="2" />
              <path
                d="M10 10 C15 14, 18 19, 22 22"
                stroke="#AEE4DD"
                stroke-width="2.5"
                stroke-linecap="round"
              />
              <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
            </svg>
            <div>
              <h1 class="font-display text-2xl font-bold tracking-wide text-[#1F1A17]">MARBLES</h1>
              <p class="font-typewriter text-[11px] tracking-wider text-[#6E6254] uppercase">
                Sidecar Ledger
              </p>
            </div>
          </div>

          <span
            class={`font-typewriter inline-flex -rotate-1 items-center gap-2 border-2 px-2.5 py-1 text-[11px] font-bold tracking-wider uppercase ${statusConfig.stampClass}`}
          >
            <span class={`h-2 w-2 border border-[#1F1A17] ${statusConfig.dotClass}`}></span>
            {statusConfig.label}
          </span>
        </div>

        <div class="font-typewriter mt-5 border-2 border-[#1F1A17] bg-[#FAF4E8] p-4 text-xs">
          <div class="flex items-center justify-between border-b border-dashed border-[#CBBBA0] py-2">
            <span class="font-bold tracking-wider text-[#5C5044] uppercase">Endpoint</span>
            <code class="font-bold text-[#1F1A17]">
              {port !== null ? `127.0.0.1:${port}` : "—"}
            </code>
          </div>

          <div class="flex items-center justify-between border-b border-dashed border-[#CBBBA0] py-2">
            <span class="font-bold tracking-wider text-[#5C5044] uppercase">Service</span>
            <span class="text-[#1F1A17]">{health?.service ?? "—"}</span>
          </div>

          <div
            class={`flex items-center justify-between py-2 ${lastChecked ? "border-b border-dashed border-[#CBBBA0]" : ""}`}
          >
            <span class="font-bold tracking-wider text-[#5C5044] uppercase">Health</span>
            <span class="text-[#1F1A17]">{health?.status ?? "—"}</span>
          </div>

          {#if lastChecked}
            <div class="flex items-center justify-between py-2">
              <span class="font-bold tracking-wider text-[#5C5044] uppercase">Checked</span>
              <span class="text-[#1F1A17]">{lastChecked}</span>
            </div>
          {/if}
        </div>

        {#if errorMessage}
          <div class="mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]">
            <p class="font-typewriter font-bold uppercase">Backend Connection Error</p>
            <p class="font-typewriter mt-1 break-words">{errorMessage}</p>
          </div>
        {/if}

        <div class="mt-6 flex items-center justify-between gap-4">
          <button
            type="button"
            onclick={() => (screen = "start")}
            class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FAF4E8]"
          >
            ← Back
          </button>

          <button
            type="button"
            onclick={checkBackendHealth}
            disabled={status === "connecting"}
            class="ink-btn font-typewriter cursor-pointer bg-[#2A8C82] px-4 py-2 text-xs font-bold tracking-wider text-[#FFFDF8] uppercase hover:bg-[#23776E] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {status === "connecting" ? "Checking..." : "Refresh Health"}
          </button>
        </div>
      </div>
    </section>
  {/if}
</main>
