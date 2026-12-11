<script lang="ts">
  import { onMount } from "svelte";
  import { invoke } from "@tauri-apps/api/core";
  import LeadReassignmentWorkspace from "./components/LeadReassignmentWorkspace.svelte";

  interface HealthResponse {
    status: string;
    service: string;
  }

  interface ConfigStatusResponse {
    exists: boolean;
    path: string;
  }

  interface AuthenticateResponse {
    authenticated: boolean;
  }

  interface SalesRepsResponse {
    sales_reps: string[];
  }

  type AuthResult =
    | { ok: true }
    | { ok: false; kind: "invalid" | "missing" | "network" | "error"; message: string };

  type Screen = "start" | "login" | "loading" | "workspace";

  const SALES_REPS_TIMEOUT_MS = 15_000;

  let screen = $state<Screen>("start");
  let isExiting = $state(false);
  let isCheckingConfig = $state(false);
  let beginStatus = $state<"Checking..." | "Authenticating...">("Checking...");
  let port: number | null = null;
  let backendError = $state<string | null>(null);
  let actionError = $state<string | null>(null);
  let isRetryingBackend = $state(false);

  let username = $state("");
  let password = $state("");
  let securityToken = $state("");
  let showPassword = $state(false);
  let showSecurityToken = $state(false);
  let isSavingConfig = $state(false);
  let loginSubmitStatus = $state<"Saving..." | "Authenticating...">("Saving...");
  let loginReason = $state<"missing" | "invalid">("missing");
  let loginError = $state<string | null>(null);
  let loginErrorTitle = $state("Unable to Save Credentials");

  let salesReps = $state<string[]>([]);
  let loadingError = $state<string | null>(null);
  let isLoadingTimeout = $state(false);
  let activeSalesRepsController: AbortController | null = null;
  let salesRepsRequestId = 0;

  function extractErrorMessage(err: unknown, fallback: string): string {
    if (err instanceof Error) return err.message;
    if (typeof err === "string") return err;
    return fallback;
  }

  async function getBackendPort(): Promise<number> {
    if (port !== null) {
      return port;
    }
    const backendPort = await invoke<number>("get_backend_port");
    port = backendPort;
    return backendPort;
  }

  async function checkBackendHealth(showRetrying = false) {
    if (showRetrying) {
      isRetryingBackend = true;
    }

    try {
      const backendPort = await getBackendPort();

      const response = await fetch(`http://127.0.0.1:${backendPort}/health`);
      if (!response.ok) {
        throw new Error(`Health check failed with HTTP ${response.status}`);
      }

      const data = (await response.json()) as HealthResponse;
      if (data.status !== "ok") {
        throw new Error("Background engine reported an unhealthy status.");
      }

      backendError = null;
    } catch (err) {
      backendError = extractErrorMessage(err, "Unable to reach the background engine.");
    } finally {
      isRetryingBackend = false;
    }
  }

  async function runAuthenticate(backendPort: number): Promise<AuthResult> {
    let response: Response;
    try {
      response = await fetch(`http://127.0.0.1:${backendPort}/authenticate`, {
        method: "POST",
      });
    } catch (err) {
      return {
        ok: false,
        kind: "network",
        message: extractErrorMessage(err, "Unable to reach the background engine."),
      };
    }

    if (response.status === 401) {
      return { ok: false, kind: "invalid", message: await parseApiError(response) };
    }
    if (response.status === 404) {
      return { ok: false, kind: "missing", message: await parseApiError(response) };
    }
    if (!response.ok) {
      return { ok: false, kind: "error", message: await parseApiError(response) };
    }

    const data = (await response.json()) as AuthenticateResponse;
    if (data.authenticated === true) {
      return { ok: true };
    }
    return { ok: false, kind: "invalid", message: "Invalid credentials" };
  }

  async function handleBegin() {
    isCheckingConfig = true;
    beginStatus = "Checking...";
    actionError = null;

    try {
      let backendPort: number;
      let response: Response;
      try {
        backendPort = await getBackendPort();
        response = await fetch(`http://127.0.0.1:${backendPort}/config/status`);
      } catch (err) {
        backendError = extractErrorMessage(err, "Unable to reach the background engine.");
        return;
      }

      backendError = null;
      if (!response.ok) {
        actionError = `Config check failed with HTTP ${response.status}`;
        return;
      }

      const data = (await response.json()) as ConfigStatusResponse;
      if (!data.exists) {
        loginReason = "missing";
        loginError = null;
        showPassword = false;
        showSecurityToken = false;
        screen = "login";
        return;
      }

      beginStatus = "Authenticating...";
      const auth = await runAuthenticate(backendPort);
      if (auth.ok) {
        void loadSalesReps(backendPort);
      } else if (auth.kind === "invalid") {
        loginReason = "invalid";
        username = "";
        password = "";
        securityToken = "";
        loginError = null;
        showPassword = false;
        showSecurityToken = false;
        screen = "login";
      } else if (auth.kind === "missing") {
        loginReason = "missing";
        loginError = null;
        showPassword = false;
        showSecurityToken = false;
        screen = "login";
      } else if (auth.kind === "network") {
        backendError = auth.message;
      } else {
        actionError = auth.message;
      }
    } catch (err) {
      actionError = extractErrorMessage(err, "Failed to check configuration");
    } finally {
      isCheckingConfig = false;
      beginStatus = "Checking...";
    }
  }

  function handleLoginBack() {
    loginError = null;
    password = "";
    securityToken = "";
    showPassword = false;
    showSecurityToken = false;
    screen = "start";
  }

  async function parseApiError(response: Response): Promise<string> {
    try {
      const body = (await response.json()) as {
        detail?: string | Array<{ msg?: string }>;
      };
      if (typeof body.detail === "string" && body.detail.trim()) {
        return body.detail;
      }
      if (Array.isArray(body.detail) && body.detail.length > 0) {
        const messages = body.detail
          .map((item) => item.msg?.trim())
          .filter((msg): msg is string => Boolean(msg));
        if (messages.length > 0) {
          return messages.join("; ");
        }
      }
    } catch {
      // Ignore JSON parse errors and fall back to status text.
    }
    return `Request failed with HTTP ${response.status}`;
  }

  async function handleLoginSubmit(event: SubmitEvent) {
    event.preventDefault();

    const trimmedUsername = username.trim();
    if (!trimmedUsername) {
      loginErrorTitle = "Unable to Save Credentials";
      loginError = "Please enter your Salesforce username.";
      return;
    }
    if (!password.trim()) {
      loginErrorTitle = "Unable to Save Credentials";
      loginError = "Please enter your Salesforce password.";
      return;
    }
    if (!securityToken.trim()) {
      loginErrorTitle = "Unable to Save Credentials";
      loginError = "Please enter your Salesforce security token.";
      return;
    }

    isSavingConfig = true;
    loginSubmitStatus = "Saving...";
    loginError = null;

    try {
      let backendPort: number;
      let response: Response;
      try {
        backendPort = await getBackendPort();
        response = await fetch(`http://127.0.0.1:${backendPort}/config`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: trimmedUsername,
            password,
            security_token: securityToken,
          }),
        });
      } catch (err) {
        backendError = extractErrorMessage(err, "Unable to reach the background engine.");
        loginError = null;
        return;
      }

      backendError = null;
      if (!response.ok) {
        loginErrorTitle = "Unable to Save Credentials";
        loginError = await parseApiError(response);
        return;
      }

      loginSubmitStatus = "Authenticating...";
      const auth = await runAuthenticate(backendPort);
      if (auth.ok) {
        password = "";
        securityToken = "";
        showPassword = false;
        showSecurityToken = false;
        loginError = null;
        loginReason = "missing";
        void loadSalesReps(backendPort);
      } else if (auth.kind === "invalid") {
        loginReason = "invalid";
        loginError = null;
      } else if (auth.kind === "network") {
        backendError = auth.message;
        loginError = null;
      } else {
        loginErrorTitle = "Authentication Error";
        loginError = auth.message;
      }
    } catch (err) {
      loginErrorTitle = "Unable to Save Credentials";
      loginError = extractErrorMessage(err, "Failed to save Salesforce credentials");
    } finally {
      isSavingConfig = false;
      loginSubmitStatus = "Saving...";
    }
  }

  function handleReturnToStart() {
    salesRepsRequestId += 1;
    if (activeSalesRepsController) {
      activeSalesRepsController.abort();
      activeSalesRepsController = null;
    }
    loadingError = null;
    isLoadingTimeout = false;
    salesReps = [];
    actionError = null;
    screen = "start";
  }

  async function loadSalesReps(backendPort: number) {
    if (activeSalesRepsController) {
      activeSalesRepsController.abort();
    }
    const requestId = ++salesRepsRequestId;
    salesReps = [];
    loadingError = null;
    isLoadingTimeout = false;
    backendError = null;
    screen = "loading";

    const controller = new AbortController();
    activeSalesRepsController = controller;
    let timedOut = false;
    const timeoutId = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, SALES_REPS_TIMEOUT_MS);

    try {
      const response = await fetch(`http://127.0.0.1:${backendPort}/sales-reps`, {
        signal: controller.signal,
      });
      if (requestId !== salesRepsRequestId) {
        return;
      }
      if (!response.ok) {
        isLoadingTimeout = false;
        loadingError = await parseApiError(response);
        return;
      }

      const data = (await response.json()) as SalesRepsResponse;
      if (requestId !== salesRepsRequestId) {
        return;
      }
      if (!Array.isArray(data.sales_reps)) {
        throw new Error("Received an unexpected sales reps response format.");
      }

      salesReps = data.sales_reps;
      screen = "workspace";
    } catch (err) {
      if (requestId !== salesRepsRequestId) {
        return;
      }
      if (timedOut) {
        isLoadingTimeout = true;
        loadingError = "Timeout reached. Retrieving sales reps took longer than 15 seconds.";
      } else if (err instanceof DOMException && err.name === "AbortError") {
        // Ignore manual cancellation (e.g., returning to start screen or unmount).
      } else {
        isLoadingTimeout = false;
        loadingError = extractErrorMessage(err, "Unable to retrieve sales reps.");
      }
    } finally {
      window.clearTimeout(timeoutId);
      if (activeSalesRepsController === controller) {
        activeSalesRepsController = null;
      }
    }
  }

  async function handleExit() {
    isExiting = true;
    actionError = null;

    try {
      await invoke("exit_app");
    } catch (err) {
      isExiting = false;
      actionError = extractErrorMessage(err, "Failed to exit app");
    }
  }

  onMount(() => {
    void checkBackendHealth();
    return () => {
      salesRepsRequestId += 1;
      activeSalesRepsController?.abort();
      activeSalesRepsController = null;
    };
  });
</script>

<main class="paper-bg flex min-h-screen items-center justify-center p-6 text-[#1F1A17]">
  {#snippet backendDownNotice()}
    {#if backendError}
      <div class="mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-left text-xs text-[#9E2A1C]">
        <div class="flex items-center justify-between gap-3">
          <p class="font-typewriter font-bold uppercase">Background Engine Unavailable</p>
          <button
            type="button"
            onclick={() => checkBackendHealth(true)}
            disabled={isRetryingBackend}
            class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-2.5 py-1 text-[10px] font-bold tracking-wider text-[#9E2A1C] uppercase hover:bg-[#FAF4E8] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isRetryingBackend ? "Retrying..." : "Retry"}
          </button>
        </div>
        <p class="font-typewriter mt-1 break-words">{backendError}</p>
      </div>
    {/if}
  {/snippet}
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
            onclick={handleBegin}
            disabled={isCheckingConfig || isExiting}
            class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-5 py-3 text-sm font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isCheckingConfig ? beginStatus : "Begin"}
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

        {@render backendDownNotice()}

        {#if actionError}
          <div class="mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-left text-xs text-[#9E2A1C]">
            <p class="font-typewriter font-bold uppercase">Notice</p>
            <p class="font-typewriter mt-1 break-words">{actionError}</p>
          </div>
        {/if}
      </div>
    </section>
  {:else if screen === "login"}
    {#snippet eyeIcon(visible: boolean)}
      {#if visible}
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a21.77 21.77 0 0 1 5.06-6.94" />
          <path d="M9.9 4.24A10.94 10.94 0 0 1 12 4c7 0 11 8 11 8a21.8 21.8 0 0 1-2.16 3.19" />
          <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" />
          <line x1="1" y1="1" x2="23" y2="23" />
        </svg>
      {:else}
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      {/if}
    {/snippet}

    <section class="ink-card w-full max-w-lg p-3">
      <div class="border border-dashed border-[#CBBBA0] p-6">
        <div class="flex items-center gap-3 border-b-2 border-[#1F1A17] pb-4">
          <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <circle cx="16" cy="16" r="13" fill="#F4B942" stroke="#1F1A17" stroke-width="2" />
            <path
              d="M10 11 C15 13, 18 19, 22 21"
              stroke="#FFF3C4"
              stroke-width="2.5"
              stroke-linecap="round"
            />
            <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
          </svg>
          <div>
            <h1 class="font-display text-2xl font-bold tracking-wide text-[#1F1A17]">Login</h1>
            <p class="font-typewriter text-[11px] tracking-wider text-[#6E6254] uppercase">
              Salesforce Credentials
            </p>
          </div>
        </div>

        {#if loginReason === "invalid"}
          <div
            role="alert"
            class="mt-4 border-2 border-[#9E2A1C] bg-[#FDE8E5] px-3.5 py-2.5 text-left text-xs text-[#9E2A1C]"
          >
            <p class="font-typewriter font-bold uppercase">Invalid Credentials</p>
            <p class="font-typewriter mt-1">
              Invalid credentials. Please re-enter your Salesforce credentials to update your saved configuration.
            </p>
          </div>
        {:else}
          <p class="font-display mt-4 border-2 border-dashed border-[#CBBBA0] bg-[#FAF4E8] px-3.5 py-2.5 text-sm text-[#3F362E]">
            There don't seem to be any Salesforce credentials saved yet — please add them now!
          </p>
        {/if}

        <form onsubmit={handleLoginSubmit} class="mt-5 space-y-4">
          <div>
            <label
              for="sf-username"
              class="font-typewriter block text-[11px] font-bold tracking-wider text-[#5C5044] uppercase"
            >
              Salesforce Username
            </label>
            <input
              id="sf-username"
              type="text"
              autocomplete="username"
              bind:value={username}
              placeholder="name@company.com"
              required
              disabled={isSavingConfig}
              class="ink-input font-typewriter mt-1.5 w-full px-3 py-2 text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:opacity-60"
            />
          </div>

          <div>
            <label
              for="sf-password"
              class="font-typewriter block text-[11px] font-bold tracking-wider text-[#5C5044] uppercase"
            >
              Salesforce Password
            </label>
            <div class="relative mt-1.5">
              <input
                id="sf-password"
                type={showPassword ? "text" : "password"}
                autocomplete="current-password"
                bind:value={password}
                placeholder="••••••••••••"
                required
                disabled={isSavingConfig}
                class="ink-input font-typewriter w-full py-2 pr-11 pl-3 text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:opacity-60"
              />
              <button
                type="button"
                onclick={() => (showPassword = !showPassword)}
                disabled={isSavingConfig}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                class="absolute inset-y-0 right-0 flex cursor-pointer items-center px-3 text-[#5C5044] hover:text-[#1F1A17] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {@render eyeIcon(showPassword)}
              </button>
            </div>
          </div>

          <div>
            <label
              for="sf-token"
              class="font-typewriter block text-[11px] font-bold tracking-wider text-[#5C5044] uppercase"
            >
              Salesforce Security Token
            </label>
            <div class="relative mt-1.5">
              <input
                id="sf-token"
                type={showSecurityToken ? "text" : "password"}
                autocomplete="off"
                bind:value={securityToken}
                placeholder="••••••••••••"
                required
                disabled={isSavingConfig}
                class="ink-input font-typewriter w-full py-2 pr-11 pl-3 text-sm text-[#1F1A17] placeholder:text-[#9E8F7B] disabled:opacity-60"
              />
              <button
                type="button"
                onclick={() => (showSecurityToken = !showSecurityToken)}
                disabled={isSavingConfig}
                aria-label={showSecurityToken ? "Hide security token" : "Show security token"}
                aria-pressed={showSecurityToken}
                class="absolute inset-y-0 right-0 flex cursor-pointer items-center px-3 text-[#5C5044] hover:text-[#1F1A17] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {@render eyeIcon(showSecurityToken)}
              </button>
            </div>
          </div>

          {#if loginError}
            <div class="border-2 border-[#9E2A1C] bg-[#FDE8E5] p-3 text-xs text-[#9E2A1C]">
              <p class="font-typewriter font-bold uppercase">{loginErrorTitle}</p>
              <p class="font-typewriter mt-1 break-words">{loginError}</p>
            </div>
          {/if}

          {@render backendDownNotice()}

          <div class="mt-6 flex items-center justify-end gap-3 border-t border-dashed border-[#D8CCB8] pt-5">
            <button
              type="button"
              onclick={handleLoginBack}
              disabled={isSavingConfig}
              class="ink-btn font-typewriter cursor-pointer bg-[#FFFDF8] px-4 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#FAF4E8] disabled:cursor-not-allowed disabled:opacity-50"
            >
              Back
            </button>

            <button
              type="submit"
              disabled={isSavingConfig}
              class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-5 py-2 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isSavingConfig ? loginSubmitStatus : "Continue"}
            </button>
          </div>
        </form>
      </div>
    </section>
  {:else if screen === "loading"}
    <section class="ink-card w-full max-w-lg p-3">
      <div class="border border-dashed border-[#CBBBA0] p-6">
        <div class="flex items-center gap-3 border-b-2 border-[#1F1A17] pb-4">
          <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <circle cx="16" cy="16" r="13" fill="#E05A47" stroke="#1F1A17" stroke-width="2" />
            <path
              d="M10 10 C15 14, 18 19, 22 22"
              stroke="#FFD1C9"
              stroke-width="2.5"
              stroke-linecap="round"
            />
            <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
          </svg>
          <div>
            <h1 class="font-display text-2xl font-bold tracking-wide text-[#1F1A17]">MARBLES</h1>
            <p class="font-typewriter text-[11px] tracking-wider text-[#6E6254] uppercase">
              Preparing Workspace
            </p>
          </div>
        </div>

        {#if !loadingError}
          <div
            role="status"
            aria-live="polite"
            class="mt-5 border-2 border-dashed border-[#CBBBA0] bg-[#FAF4E8] px-5 py-8 text-center"
          >
            <div class="mb-5 flex justify-center gap-4" aria-hidden="true">
              <svg width="28" height="28" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-1">
                <circle cx="16" cy="16" r="13" fill="#2A8C82" stroke="#1F1A17" stroke-width="2" />
                <path d="M10 11 C15 13, 18 19, 22 21" stroke="#AEE4DD" stroke-width="2.5" stroke-linecap="round" />
                <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
              </svg>
              <svg width="28" height="28" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-2">
                <circle cx="16" cy="16" r="13" fill="#F4B942" stroke="#1F1A17" stroke-width="2" />
                <path d="M10 11 C15 13, 18 19, 22 21" stroke="#FFF3C4" stroke-width="2.5" stroke-linecap="round" />
                <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
              </svg>
              <svg width="28" height="28" viewBox="0 0 32 32" fill="none" class="marble-dot marble-dot-3">
                <circle cx="16" cy="16" r="13" fill="#E05A47" stroke="#1F1A17" stroke-width="2" />
                <path d="M10 11 C15 13, 18 19, 22 21" stroke="#FFD1C9" stroke-width="2.5" stroke-linecap="round" />
                <circle cx="11" cy="10" r="2" fill="#FFFDF8" />
              </svg>
            </div>

            <p class="font-typewriter text-xs font-bold tracking-wider text-[#1F1A17] uppercase">
              Retrieving Sales Reps...
            </p>
            <p class="font-display mt-2 text-sm italic text-[#5C5044]">
              Gathering your Salesforce roster before opening the workspace.
            </p>
          </div>
        {:else}
          <div
            role="alert"
            class="mt-5 border-2 border-[#9E2A1C] bg-[#FDE8E5] p-4 text-left text-xs text-[#9E2A1C]"
          >
            <p class="font-typewriter font-bold uppercase">
              {isLoadingTimeout ? "Timeout Reached" : "Unable to Retrieve Sales Reps"}
            </p>
            <p class="font-typewriter mt-1.5 break-words">{loadingError}</p>
          </div>

          <div class="mt-6 flex items-center justify-end border-t border-dashed border-[#D8CCB8] pt-5">
            <button
              type="button"
              onclick={handleReturnToStart}
              class="ink-btn font-typewriter cursor-pointer bg-[#F4B942] px-5 py-2.5 text-xs font-bold tracking-wider text-[#1F1A17] uppercase hover:bg-[#F7C762]"
            >
              Return to Start Screen
            </button>
          </div>
        {/if}
      </div>
    </section>
  {:else}
    <LeadReassignmentWorkspace
      {salesReps}
      {getBackendPort}
      {parseApiError}
      onBack={handleReturnToStart}
      onBackendError={(msg) => (backendError = msg)}
      backendNotice={backendDownNotice}
    />
  {/if}
</main>
