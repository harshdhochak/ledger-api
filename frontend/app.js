let authMode = "login";
let cachedWallets = [];

function getToken() {
  return localStorage.getItem("ledger_token");
}

function authHeaders(extra = {}) {
  return {
    "Content-Type": "application/json",
    Authorization: `Bearer ${getToken()}`,
    ...extra,
  };
}

function showToast(message, isError = false) {
  const toast = document.getElementById("toast");
  const box = document.getElementById("toast-box");
  toast.classList.remove("hidden");
  box.textContent = message;
  box.className = isError
    ? "px-4 py-3 rounded-lg text-sm border bg-rose-500/10 border-rose-500/30 text-rose-300"
    : "px-4 py-3 rounded-lg text-sm border bg-emerald-500/10 border-emerald-500/30 text-emerald-300";
  setTimeout(() => toast.classList.add("hidden"), 5000);
}

function generateIdemKey() {
  const randomPart = Math.random().toString(36).substring(2, 8).toUpperCase();
  document.getElementById("tx-idem").value = `TX-${Date.now()}-${randomPart}`;
}

function switchAuthTab(mode) {
  authMode = mode;
  const loginTab = document.getElementById("tab-login");
  const regTab = document.getElementById("tab-register");
  const nameField = document.getElementById("name-field");
  const submitBtn = document.getElementById("auth-submit");

  if (mode === "register") {
    regTab.className = "flex-1 py-2 text-sm font-medium rounded-md bg-emerald-600 text-white transition";
    loginTab.className = "flex-1 py-2 text-sm font-medium rounded-md text-slate-400 hover:text-white transition";
    nameField.classList.remove("hidden");
    submitBtn.textContent = "Create Account";
  } else {
    loginTab.className = "flex-1 py-2 text-sm font-medium rounded-md bg-emerald-600 text-white transition";
    regTab.className = "flex-1 py-2 text-sm font-medium rounded-md text-slate-400 hover:text-white transition";
    nameField.classList.add("hidden");
    submitBtn.textContent = "Sign In";
  }
}

async function handleAuth(e) {
  e.preventDefault();
  const email = document.getElementById("auth-email").value.trim();
  const password = document.getElementById("auth-password").value;
  const fullName = document.getElementById("auth-name").value.trim() || "User";

  const endpoint = authMode === "register" ? "/auth/register" : "/auth/login";
  const payload =
    authMode === "register"
      ? { email, full_name: fullName, password }
      : { email, password };

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Authentication failed");

    localStorage.setItem("ledger_token", data.access_token);
    localStorage.setItem("ledger_email", email);
    enterDashboard();
  } catch (err) {
    showToast(err.message, true);
  }
}

function logout() {
  localStorage.removeItem("ledger_token");
  localStorage.removeItem("ledger_email");
  document.getElementById("dashboard-view").classList.add("hidden");
  document.getElementById("auth-view").classList.remove("hidden");
  document.getElementById("user-badge").classList.add("hidden");
  document.getElementById("logout-btn").classList.add("hidden");
}

function enterDashboard() {
  document.getElementById("auth-view").classList.add("hidden");
  document.getElementById("dashboard-view").classList.remove("hidden");

  const badge = document.getElementById("user-badge");
  badge.textContent = localStorage.getItem("ledger_email") || "Authenticated";
  badge.classList.remove("hidden");
  document.getElementById("logout-btn").classList.remove("hidden");

  generateIdemKey();
  refreshAll();
}

async function refreshAll() {
  await Promise.all([loadWallets(), loadAnalytics(), loadTransactions()]);
}

async function loadWallets() {
  const grid = document.getElementById("wallets-grid");
  try {
    const res = await fetch("/wallets", { headers: authHeaders() });
    if (res.status === 401) return logout();
    const wallets = await res.json();
    cachedWallets = wallets;
    updateSplitCurrencyLabel();

    if (!wallets.length) {
      grid.innerHTML = `<div class="col-span-full bg-slate-900/60 border border-dashed border-slate-800 rounded-xl p-6 text-center text-xs text-slate-400">No wallets yet. Create an INR or USD wallet below to start transacting.</div>`;
      return;
    }

    const symbols = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };
    grid.innerHTML = wallets
      .map(
        (w) => `
        <div class="bg-slate-900 border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="text-xs font-mono text-slate-400">Wallet #${w.id}</span>
              <span class="text-xs font-semibold px-2 py-0.5 rounded bg-slate-800 text-emerald-400 border border-slate-700">${w.currency}</span>
            </div>
            <h4 class="text-sm font-medium text-slate-200">${w.name}</h4>
            <p class="text-2xl font-bold text-white mt-2 tracking-tight">
              ${symbols[w.currency] || ""}${Number(w.balance).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            </p>
          </div>
          <div class="mt-4 pt-3 border-t border-slate-800/80 flex justify-between items-center">
            <button onclick="downloadCsv(${w.id}, '${w.currency}')" class="text-xs text-emerald-400 hover:text-emerald-300 font-medium">
              ↓ Export Statement (.csv)
            </button>
          </div>
        </div>`
      )
      .join("");
  } catch (err) {
    showToast("Failed to load wallets", true);
  }
}

async function handleCreateWallet(e) {
  e.preventDefault();
  const payload = {
    name: document.getElementById("w-name").value.trim(),
    currency: document.getElementById("w-currency").value,
    initial_deposit: parseFloat(document.getElementById("w-deposit").value || "0"),
  };

  try {
    const res = await fetch("/wallets", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Could not create wallet");

    document.getElementById("w-name").value = "";
    showToast(`Created wallet #${data.id} (${data.currency})`);
    refreshAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleTransfer(e) {
  e.preventDefault();
  const idemKey = document.getElementById("tx-idem").value.trim();
  const payload = {
    from_wallet_id: parseInt(document.getElementById("tx-from").value, 10),
    to_wallet_id: parseInt(document.getElementById("tx-to").value, 10),
    amount: parseFloat(document.getElementById("tx-amount").value),
    category: document.getElementById("tx-category").value,
    description: document.getElementById("tx-desc").value.trim(),
  };

  try {
    const res = await fetch("/wallets/transfer", {
      method: "POST",
      headers: authHeaders({ "Idempotency-Key": idemKey }),
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Transfer failed");

    showToast(
      `Ref ${data.transaction_ref}: Debited ${data.debited_amount}, Credited ${data.credited_amount} (${data.currency_pair}). Re-click submit with same key to test idempotency!`
    );
    refreshAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

function updateSplitCurrencyLabel() {
  const label = document.getElementById("sp-bill-label");
  const payerInput = document.getElementById("sp-payer");
  if (!label || !payerInput) return;

  const walletId = parseInt(payerInput.value, 10);
  const wallet = cachedWallets.find((w) => w.id === walletId);
  label.textContent = wallet
    ? `Total Bill Amount (${wallet.currency})`
    : "Total Bill Amount";
}

async function handleSplitExpense(e) {
  e.preventDefault();
  const payerWalletId = parseInt(document.getElementById("sp-payer").value, 10);
  const totalAmount = parseFloat(document.getElementById("sp-total").value);
  const category = document.getElementById("sp-category").value;
  const description = document.getElementById("sp-desc").value.trim();
  const rawShares = document.getElementById("sp-shares").value.trim();

  try {
    const participants = rawShares.split(",").map((pair) => {
      const [wId, amt] = pair.split(":").map((s) => s.trim());
      if (!wId || !amt || isNaN(Number(wId)) || isNaN(Number(amt))) {
        throw new Error("Format shares as wallet_id:amount, e.g. 1:250, 2:250");
      }
      return {
        wallet_id: parseInt(wId, 10),
        share_amount: parseFloat(amt),
      };
    });

    const res = await fetch("/wallets/split-expense", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        payer_wallet_id: payerWalletId,
        total_amount: totalAmount,
        category,
        description,
        participants,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Split failed");

    showToast(`Split settled (${data.transaction_ref}) across ${participants.length} participant wallets.`);
    refreshAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function loadAnalytics() {
  const tbody = document.getElementById("analytics-body");
  try {
    const res = await fetch("/analytics/burn-summary", { headers: authHeaders() });
    if (!res.ok) return;
    const data = await res.json();

    if (!data.categories || !data.categories.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="py-4 px-3 text-xs text-slate-500">No ledger entries yet.</td></tr>`;
      return;
    }

    const totalOutflow = data.categories.reduce((acc, r) => acc + Number(r.total_spent), 0);

    tbody.innerHTML = data.categories
      .map((row) => {
        const spent = Number(row.total_spent);
        const pct = totalOutflow > 0 ? ((spent / totalOutflow) * 100).toFixed(1) : "0.0";
        return `
        <tr class="hover:bg-slate-800/40">
          <td class="py-2.5 px-3 font-mono text-xs text-emerald-400">#${row.spend_rank}</td>
          <td class="py-2.5 px-3 font-medium">${row.category}</td>
          <td class="py-2.5 px-3 text-slate-400">${row.tx_count}</td>
          <td class="py-2.5 px-3 text-rose-300">${spent.toFixed(2)}</td>
          <td class="py-2.5 px-3 text-emerald-300">${Number(row.total_received).toFixed(2)}</td>
          <td class="py-2.5 px-3">
            <div class="flex items-center gap-2">
              <div class="w-full bg-slate-800 rounded-full h-1.5 overflow-hidden">
                <div class="bg-emerald-500 h-1.5 rounded-full" style="width: ${pct}%"></div>
              </div>
              <span class="text-xs font-mono text-slate-400 w-12 text-right">${pct}%</span>
            </div>
          </td>
        </tr>`;
      })
      .join("");
  } catch (err) {
    console.error(err);
  }
}

function formatTimestamp(isoString) {
  if (!isoString) return "-";
  const d = new Date(isoString.endsWith("Z") ? isoString : `${isoString}Z`);
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

async function loadTransactions() {
  const tbody = document.getElementById("tx-history-body");
  if (!tbody) return;
  try {
    const res = await fetch("/wallets/transactions", { headers: authHeaders() });
    if (!res.ok) return;
    const rows = await res.json();

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="py-4 px-3 text-xs text-slate-500">No transactions yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map(
        (tx) => `
        <tr class="hover:bg-slate-800/40">
          <td class="py-2.5 px-3 text-xs text-slate-400 whitespace-nowrap">${formatTimestamp(tx.created_at)}</td>
          <td class="py-2.5 px-3 font-mono text-xs text-slate-400">${tx.transaction_ref}</td>
          <td class="py-2.5 px-3 text-xs">Wallet #${tx.wallet_id}</td>
          <td class="py-2.5 px-3 text-xs font-semibold ${tx.entry_type === "DEBIT" ? "text-rose-400" : "text-emerald-400"}">${tx.entry_type}</td>
          <td class="py-2.5 px-3 text-xs">${tx.category}</td>
          <td class="py-2.5 px-3 font-medium">${tx.entry_type === "DEBIT" ? "-" : "+"}${Number(tx.amount).toFixed(2)} ${tx.currency}</td>
          <td class="py-2.5 px-3 text-xs text-slate-400">${tx.description || "-"}</td>
        </tr>`
      )
      .join("");
  } catch (err) {
    console.error(err);
  }
}

async function downloadCsv(walletId, currency) {
  try {
    const res = await fetch(`/analytics/wallets/${walletId}/statement.csv`, {
      headers: { Authorization: `Bearer ${getToken()}` },
    });
    if (!res.ok) throw new Error("Failed to export statement");

    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `wallet_${walletId}_${currency}_statement.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  } catch (err) {
    showToast(err.message, true);
  }
}

if (getToken()) {
  enterDashboard();
}