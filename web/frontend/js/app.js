/**
 * AutoMorph Management Dashboard — Client Application
 * Interacts with FastAPI backend for metrics, live SSE log streaming,
 * and multi-step YAML configuration wizards.
 */

'use strict';

// ---------------------------------------------------------------------------
// Global Application State
// ---------------------------------------------------------------------------
const state = {
  status: null,
  config: null,
  configuredApps: [],
  globalRepos: [],
  activeTab: 'apps',
  activeSearch: '',
  appFilter: 'all',
  currentFilesPath: '',
  currentResultJson: null,
  cachedFilesData: null,
  eventSource: null,
  isStreaming: false,
  streamStartTime: null,
  streamTimerInterval: null,
  updateInfo: null,
  morpheUpdateInfo: null,
  morpheUpdating: false,
  repoVersions: null,
  repoVersionsLoading: false,
  downloadingRepoKeys: new Set(),
  updatingAllRepos: false,

  wizard: {
    step: 1,
    selectedPackage: '',
    selectedAppName: '',
    selectedIconUrl: '',
    isCustomPackage: false,
    suggestedRepos: [],
    repos: new Set(),
    repoChannels: {},
    aliases: [],
  },

  wizardPatches: {
    repoPatches: {}, // owner -> { repoUrl, owner, channel, patches: [] }
    selectedRepoOwner: 'all',
    patchFilter: 'all',
    scopeFilter: 'all',
    patchSearch: '',
  },

  editApp: {
    package: '',
    appName: '',
    iconUrl: '',
    repos: new Set(),
    repoChannels: {},
    aliases: [],
    activeTab: 'repos',
    repoPatches: {}, // owner -> { repoUrl, owner, channel, patches: [] }
    selectedRepoOwner: 'all',
    patchFilter: 'all',
    scopeFilter: 'all',
    patchSearch: '',
  },

  settings: null,
  emailWizard: {
    step: 1,
    recipients: [],
  }
};

// ---------------------------------------------------------------------------
// Duration & Time Formatting Helpers
// ---------------------------------------------------------------------------
function formatDuration(totalSeconds) {
  if (totalSeconds === null || totalSeconds === undefined || totalSeconds === '' || isNaN(totalSeconds)) return '--';
  const sec = Math.max(0, Math.round(Number(totalSeconds)));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) {
    return `${h}h ${m}m ${s}s`;
  }
  if (m > 0) {
    return `${m}m ${s}s`;
  }
  return `${s}s`;
}

// ---------------------------------------------------------------------------
// Initialization & Lifecycle
// ---------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', () => {
  document.body.classList.add('app-ready');
  initTheme();
  setupEventListeners();
  loadAllData();

  // Background status poll every 10 seconds
  setInterval(loadStatus, 10000);

  // Background update check on startup and every 30 minutes
  checkAppUpdates(false);
  setInterval(() => checkAppUpdates(false), 30 * 60 * 1000);
  checkMorpheUpdates(false);
  setInterval(() => checkMorpheUpdates(false), 30 * 60 * 1000);

  // Background patch repo version check on startup and every 30 minutes
  checkRepoVersions(false);
  setInterval(() => checkRepoVersions(false), 30 * 60 * 1000);

  // Hash routing for deep links (e.g., #/files or #/files/pkg)
  handleHashRouting();
  window.addEventListener('hashchange', handleHashRouting);
});

function initTheme() {
  const saved = localStorage.getItem('automorph-theme') || 'dark';
  document.documentElement.setAttribute('data-theme', saved);
  updateThemeIcon(saved);
}

function updateThemeIcon(theme) {
  const icon = document.getElementById('theme-icon');
  if (icon) {
    icon.textContent = theme === 'dark' ? 'light_mode' : 'dark_mode';
  }
}

// ---------------------------------------------------------------------------
// Event Listeners Setup
// ---------------------------------------------------------------------------
function setupEventListeners() {
  // Theme Toggle
  document.getElementById('btn-theme-toggle')?.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('automorph-theme', next);
    updateThemeIcon(next);
  });

  // Refresh Button
  document.getElementById('btn-refresh-status')?.addEventListener('click', () => {
    loadAllData(true);
  });

  // Obtainium Modal Controls
  document.getElementById('btn-obtainium-sync')?.addEventListener('click', () => openObtainiumModal());
  document.getElementById('btn-hero-obtainium')?.addEventListener('click', () => openObtainiumModal());
  document.getElementById('btn-obtainium-modal-close')?.addEventListener('click', closeObtainiumModal);
  document.getElementById('btn-obtainium-modal-close-x')?.addEventListener('click', closeObtainiumModal);
  document.getElementById('modal-obtainium')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-obtainium') closeObtainiumModal();
  });
  document.getElementById('btn-obtainium-copy-json')?.addEventListener('click', copyObtainiumJson);
  document.getElementById('btn-obtainium-copy-repo')?.addEventListener('click', copyFdroidRepoUrl);

  // Manual Base Package Upload Modal & Delete Modals Controls
  initUploadPackageModalListeners();
  initCustomPatchModalListeners();
  initDeleteAppModalListeners();
  initDeleteFileModalListeners();
  initCardMoreMenuListeners();

  // Docker Image Update Modal Controls
  document.getElementById('site-version-tag')?.addEventListener('click', openUpdateModal);
  document.getElementById('btn-update-modal-close')?.addEventListener('click', closeUpdateModal);
  document.getElementById('btn-update-modal-done')?.addEventListener('click', closeUpdateModal);
  document.getElementById('modal-docker-update')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-docker-update') closeUpdateModal();
  });
  document.getElementById('btn-update-check-again')?.addEventListener('click', () => {
    checkAppUpdates(true);
  });
  document.getElementById('btn-update-copy-cmd')?.addEventListener('click', () => {
    const cmd = document.getElementById('update-modal-cmd')?.textContent || 'docker compose pull && docker compose up -d';
    copyToClipboard(cmd.trim(), 'Upgrade command copied to clipboard!', 'Failed to copy command');
  });

  // Morphe Desktop Update Modal Controls
  document.getElementById('morphe-version-tag')?.addEventListener('click', openMorpheUpdateModal);
  document.getElementById('btn-morphe-modal-close')?.addEventListener('click', closeMorpheUpdateModal);
  document.getElementById('btn-morphe-modal-done')?.addEventListener('click', closeMorpheUpdateModal);
  document.getElementById('modal-morphe-update')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-morphe-update') closeMorpheUpdateModal();
  });
  document.getElementById('btn-morphe-check-again')?.addEventListener('click', () => {
    checkMorpheUpdates(true);
  });
  document.getElementById('btn-morphe-install-update')?.addEventListener('click', installMorpheUpdate);

  // Tabs Switching
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;
      if (tab === 'files') {
        switchTab('files', '');
      } else {
        switchTab(tab);
      }
    });
  });

  // Settings Open Downloads Button
  document.getElementById('btn-open-files')?.addEventListener('click', () => {
    switchTab('files', '');
  });
  document.getElementById('btn-browse-files')?.addEventListener('click', () => {
    switchTab('files', '');
  });

  // Files Tab Controls
  document.getElementById('btn-files-refresh')?.addEventListener('click', () => {
    loadFiles(state.currentFilesPath || '');
  });
  document.getElementById('btn-files-root')?.addEventListener('click', () => {
    loadFiles('');
  });
  document.getElementById('files-filter-input')?.addEventListener('input', () => {
    filterFilesTable();
  });

  // Result Viewer Modal Controls
  document.querySelectorAll('#modal-result-viewer .modal-tab-item').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.resTab;
      if (tab) switchResultModalTab(tab);
    });
  });
  document.getElementById('btn-res-modal-close')?.addEventListener('click', closeResultViewerModal);
  document.getElementById('btn-res-modal-close-x')?.addEventListener('click', closeResultViewerModal);
  document.getElementById('modal-result-viewer')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-result-viewer') closeResultViewerModal();
  });
  document.getElementById('btn-res-modal-copy')?.addEventListener('click', () => {
    if (!state.currentResultJson) return;
    const jsonStr = JSON.stringify(state.currentResultJson, null, 2);
    copyToClipboard(jsonStr, 'result.json copied to clipboard!', 'Failed to copy to clipboard');
  });

  // App Search Input
  document.getElementById('apps-search-input')?.addEventListener('input', (e) => {
    state.activeSearch = e.target.value.toLowerCase().trim();
    renderConfiguredApps();
  });

  // App Active/Disabled Filter Pills
  document.querySelectorAll('.filter-pill[data-app-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      state.appFilter = btn.dataset.appFilter;
      document.querySelectorAll('.filter-pill[data-app-filter]').forEach(b => {
        b.classList.toggle('active', b.dataset.appFilter === state.appFilter);
      });
      renderConfiguredApps();
    });
  });

  // Pipeline Run & Console Actions
  document.getElementById('btn-run-pipeline')?.addEventListener('click', triggerPipelineRun);
  document.getElementById('btn-view-console')?.addEventListener('click', openTerminalAndConnect);
  document.getElementById('status-badge')?.addEventListener('click', () => {
    if (state.status?.is_running) {
      openTerminalAndConnect();
    }
  });
  document.getElementById('btn-banner-open-console')?.addEventListener('click', openTerminalAndConnect);

  // Last Run Stat Card Click & Keyboard Trigger
  const lastRunCard = document.getElementById('stat-card-last-run');
  if (lastRunCard) {
    lastRunCard.addEventListener('click', openLastRunLogModal);
    lastRunCard.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openLastRunLogModal();
      }
    });
  }

  // Terminal Modal Actions
  document.getElementById('btn-term-close')?.addEventListener('click', closeTerminalModal);
  document.getElementById('btn-term-copy')?.addEventListener('click', copyTerminalOutput);
  document.getElementById('btn-term-copy-debug')?.addEventListener('click', copyDebugLog);
  document.getElementById('btn-term-stop')?.addEventListener('click', () => stopRunningPipeline());

  // Last Run Summary Modal Actions
  document.querySelectorAll('#modal-last-run-summary .modal-tab-item').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.lrsTab;
      if (tab) switchLastRunSummaryTab(tab);
    });
  });
  document.getElementById('btn-lrs-close')?.addEventListener('click', closeLastRunSummaryModal);
  document.getElementById('btn-lrs-close-x')?.addEventListener('click', closeLastRunSummaryModal);
  document.getElementById('modal-last-run-summary')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-last-run-summary') closeLastRunSummaryModal();
  });
  document.getElementById('btn-lrs-copy-log')?.addEventListener('click', () => {
    const text = document.getElementById('lrs-terminal-output')?.innerText || '';
    copyToClipboard(text, 'Console log copied to clipboard', 'Failed to copy logs');
  });
  document.getElementById('btn-lrs-copy-debug-log')?.addEventListener('click', copyDebugLog);
  document.getElementById('btn-lrs-expand-all')?.addEventListener('click', () => setAllLastRunAppsExpanded(true));
  document.getElementById('btn-lrs-collapse-all')?.addEventListener('click', () => setAllLastRunAppsExpanded(false));

  // Wizard Launch & Nav
  document.getElementById('btn-add-app-nav')?.addEventListener('click', openAddPackageWizard);
  document.getElementById('btn-wiz-cancel')?.addEventListener('click', closeWizardModal);
  document.getElementById('btn-wiz-back')?.addEventListener('click', wizardPrevStep);
  document.getElementById('btn-wiz-next')?.addEventListener('click', wizardNextStep);
  document.getElementById('btn-wiz-save')?.addEventListener('click', wizardSubmitApp);

  // Wizard Step 1: Catalog Search & Custom Toggle
  let catalogSearchTimer = null;
  document.getElementById('wiz-search-input')?.addEventListener('input', (e) => {
    clearTimeout(catalogSearchTimer);
    catalogSearchTimer = setTimeout(() => {
      searchCatalog(e.target.value.trim());
    }, 250);
  });

  document.getElementById('btn-wiz-refresh-catalog')?.addEventListener('click', async () => {
    const btn = document.getElementById('btn-wiz-refresh-catalog');
    const icon = btn?.querySelector('.material-symbols-rounded');
    if (icon) icon.style.animation = 'spin 0.8s linear infinite';
    if (btn) btn.disabled = true;
    showToast('Refreshing live catalog from Morphe...', 'info');
    try {
      await fetchMorpheCatalog(true);
      const query = document.getElementById('wiz-search-input')?.value.trim() || '';
      searchCatalog(query);
      showToast('Live catalog refreshed', 'success');
    } catch (err) {
      console.error('Failed to refresh catalog:', err);
      showToast('Failed to refresh catalog from Morphe', 'error');
    } finally {
      if (icon) icon.style.animation = '';
      if (btn) btn.disabled = false;
    }
  });

  document.getElementById('btn-wiz-toggle-custom')?.addEventListener('click', () => {
    const wrap = document.getElementById('wiz-custom-pkg-wrap');
    state.wizard.isCustomPackage = !state.wizard.isCustomPackage;
    if (state.wizard.isCustomPackage) {
      wrap.classList.remove('hidden');
      document.getElementById('wiz-catalog-results').classList.add('hidden');
      document.getElementById('btn-wiz-toggle-custom').classList.add('btn-primary');
    } else {
      wrap.classList.add('hidden');
      document.getElementById('wiz-catalog-results').classList.remove('hidden');
      document.getElementById('btn-wiz-toggle-custom').classList.remove('btn-primary');
    }
  });

  // Wizard Step 2: Custom Repo Add
  document.getElementById('btn-wiz-add-custom-repo')?.addEventListener('click', () => {
    const input = document.getElementById('wiz-custom-repo-input');
    const url = input.value.trim();
    if (url && (url.startsWith('http://') || url.startsWith('https://'))) {
      addSuggestedRepoItem({ repo_url: url, name: url, patch_count: 'Custom' }, true);
      input.value = '';
    } else {
      showToast('Please enter a valid Git repository URL.', 'warning');
    }
  });

  // Wizard Step 2: Refresh Repos from Catalog
  document.getElementById('btn-wiz-repos-refresh')?.addEventListener('click', async () => {
    const btn = document.getElementById('btn-wiz-repos-refresh');
    const icon = btn?.querySelector('.material-symbols-rounded');
    if (icon) icon.style.animation = 'spin 0.8s linear infinite';
    if (btn) btn.disabled = true;
    showToast('Refreshing live catalog from Morphe...', 'info');
    try {
      await fetchMorpheCatalog(true);
      const pkg = state.wizard.selectedPackage;
      if (pkg) {
        await loadSuggestedReposForPackage(pkg);
      }
      showToast('Repositories refreshed from live Morphe catalog', 'success');
    } catch (err) {
      console.error('Failed to refresh catalog:', err);
      showToast('Failed to refresh catalog from Morphe', 'error');
    } finally {
      if (icon) icon.style.animation = '';
      if (btn) btn.disabled = false;
    }
  });

  // Architecture Selection Change Listeners
  document.getElementById('wiz-app-arch')?.addEventListener('change', (e) => {
    const badge = document.getElementById('wiz-arch-badge');
    const sysArch = state.systemArch || 'arm64-v8a';
    if (badge) {
      if (e.target.value === sysArch) {
        badge.className = 'badge';
        badge.textContent = 'System Default';
      } else {
        badge.className = 'badge badge-info';
        badge.textContent = 'Custom';
      }
    }
  });

  document.getElementById('edit-app-arch')?.addEventListener('change', (e) => {
    const badge = document.getElementById('edit-arch-badge');
    const sysArch = state.systemArch || 'arm64-v8a';
    if (badge) {
      if (e.target.value === sysArch) {
        badge.className = 'badge';
        badge.textContent = 'System Default';
      } else {
        badge.className = 'badge badge-info';
        badge.textContent = 'Custom';
      }
    }
  });

  // Wizard Step 4: Add Alias Mapping
  document.getElementById('btn-wiz-add-alias')?.addEventListener('click', () => {
    addAliasRow();
  });

  // Wizard Step 3 (Patches Toolbar)
  document.getElementById('wiz-patch-search')?.addEventListener('input', (e) => {
    state.wizardPatches.patchSearch = e.target.value.toLowerCase().trim();
    renderWizardPatchesList();
  });

  document.getElementById('wiz-patch-repo-filter')?.addEventListener('change', (e) => {
    state.wizardPatches.selectedRepoOwner = e.target.value;
    renderWizardPatchesList();
  });

  document.querySelectorAll('#wiz-step-3 [data-wiz-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#wiz-step-3 [data-wiz-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.wizardPatches.patchFilter = btn.dataset.wizFilter || 'all';
      renderWizardPatchesList();
    });
  });

  document.querySelectorAll('#wiz-step-3 [data-wiz-scope]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#wiz-step-3 [data-wiz-scope]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.wizardPatches.scopeFilter = btn.dataset.wizScope || 'all';
      renderWizardPatchesList();
    });
  });

  document.getElementById('btn-wiz-download-options')?.addEventListener('click', () => {
    handleSeeAvailablePatches(true);
  });

  document.getElementById('btn-wiz-patches-defaults')?.addEventListener('click', () => {
    setWizardPatchesDefault();
  });

  document.getElementById('btn-wiz-patches-enable-all')?.addEventListener('click', () => {
    setWizardPatchesAll(true);
  });

  document.getElementById('btn-wiz-patches-disable-all')?.addEventListener('click', () => {
    setWizardPatchesAll(false);
  });

  // Edit App Modal Actions
  document.getElementById('btn-edit-close')?.addEventListener('click', closeEditAppModal);
  document.getElementById('btn-edit-cancel')?.addEventListener('click', closeEditAppModal);
  document.getElementById('btn-edit-save')?.addEventListener('click', saveEditAppModal);

  document.querySelectorAll('#modal-edit-app .modal-tab-item').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.editTab;
      if (tab) switchEditTab(tab);
    });
  });

  document.getElementById('btn-edit-add-custom-repo')?.addEventListener('click', () => {
    const input = document.getElementById('edit-custom-repo-input');
    const url = input?.value.trim();
    if (url && (url.startsWith('http://') || url.startsWith('https://'))) {
      addEditSuggestedRepoItem({ repo_url: url, name: url, patch_count: 'Custom' }, true);
      input.value = '';
    } else {
      showToast('Please enter a valid Git repository URL.', 'warning');
    }
  });

  // Edit App Modal Tab 1: Refresh Repos from Catalog
  document.getElementById('btn-edit-refresh-catalog')?.addEventListener('click', async () => {
    const btn = document.getElementById('btn-edit-refresh-catalog');
    const icon = btn?.querySelector('.material-symbols-rounded');
    if (icon) icon.style.animation = 'spin 0.8s linear infinite';
    if (btn) btn.disabled = true;
    showToast('Refreshing live catalog from Morphe...', 'info');
    try {
      await fetchMorpheCatalog(true);
      renderEditReposTab();
      if (state.editApp) {
        state.editApp.repoPatches = {};
      }
      showToast('Repositories refreshed from live Morphe catalog', 'success');
    } catch (err) {
      console.error('Failed to refresh catalog:', err);
      showToast('Failed to refresh catalog from Morphe', 'error');
    } finally {
      if (icon) icon.style.animation = '';
      if (btn) btn.disabled = false;
    }
  });

  document.getElementById('btn-edit-add-alias')?.addEventListener('click', () => {
    addEditAliasRow();
  });

  document.getElementById('edit-patch-repo-filter')?.addEventListener('change', (e) => {
    state.editApp.selectedRepoOwner = e.target.value;
    renderEditPatchesList();
  });

  document.getElementById('edit-patch-search')?.addEventListener('input', (e) => {
    state.editApp.patchSearch = e.target.value.toLowerCase().trim();
    renderEditPatchesList();
  });

  document.querySelectorAll('#modal-edit-app [data-edit-filter]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#modal-edit-app [data-edit-filter]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.editApp.patchFilter = btn.dataset.editFilter || 'all';
      renderEditPatchesList();
    });
  });

  document.querySelectorAll('#modal-edit-app [data-edit-scope]').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#modal-edit-app [data-edit-scope]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.editApp.scopeFilter = btn.dataset.editScope || 'all';
      renderEditPatchesList();
    });
  });

  document.getElementById('btn-edit-download-options')?.addEventListener('click', () => {
    handleSeeAvailablePatches(false);
  });

  document.getElementById('btn-edit-patches-defaults')?.addEventListener('click', () => {
    setEditPatchesDefault();
  });

  document.getElementById('btn-edit-patches-enable-all')?.addEventListener('click', () => {
    setEditPatchesAll(true);
  });

  document.getElementById('btn-edit-patches-disable-all')?.addEventListener('click', () => {
    setEditPatchesAll(false);
  });

  // Repos Tab Actions
  document.getElementById('btn-add-repo')?.addEventListener('click', promptAddGlobalRepo);
  document.getElementById('btn-check-repo-updates')?.addEventListener('click', () => checkRepoVersions(true));
  document.getElementById('btn-update-all-repos')?.addEventListener('click', downloadAllRepoUpdates);

  // Discover Available Patches Modal Actions
  document.getElementById('btn-patch-fetch-close')?.addEventListener('click', closePatchFetchModal);
  document.getElementById('btn-patch-fetch-done')?.addEventListener('click', closePatchFetchModal);
  document.getElementById('btn-patch-fetch-retry')?.addEventListener('click', () => {
    if (state.lastPatchFetchContext) {
      handleSeeAvailablePatches(state.lastPatchFetchContext.isWizard, true);
    }
  });
  document.getElementById('btn-patch-fetch-copy-log')?.addEventListener('click', copyPatchFetchLogs);
  document.getElementById('btn-patch-fetch-clear-log')?.addEventListener('click', clearPatchFetchLogs);
  // Settings Tab Actions
  document.getElementById('btn-reload-settings')?.addEventListener('click', () => loadSettings(true));
  document.getElementById('btn-update-cli')?.addEventListener('click', handleUpdateMorpheCli);
  document.getElementById('btn-save-system-settings')?.addEventListener('click', saveSystemSettings);
  document.getElementById('btn-email-test-quick')?.addEventListener('click', sendQuickTestEmail);
  document.getElementById('setting-endpoint-select')?.addEventListener('change', (e) => {
    const customGroup = document.getElementById('setting-custom-url-group');
    if (customGroup) {
      if (e.target.value === 'custom') {
        customGroup.classList.remove('hidden');
        document.getElementById('setting-custom-url')?.focus();
      } else {
        customGroup.classList.add('hidden');
      }
    }
  });

  const chkMaxOrig = document.getElementById('setting-max-original-enable');
  const inpMaxOrig = document.getElementById('setting-max-original-packages');
  chkMaxOrig?.addEventListener('change', () => {
    if (inpMaxOrig) {
      inpMaxOrig.disabled = !chkMaxOrig.checked;
      if (chkMaxOrig.checked) {
        if (!inpMaxOrig.value || parseInt(inpMaxOrig.value, 10) <= 0) {
          inpMaxOrig.value = '3';
        }
        inpMaxOrig.focus();
      } else {
        inpMaxOrig.value = '';
      }
    }
  });

  const chkMaxPatched = document.getElementById('setting-max-patched-enable');
  const inpMaxPatched = document.getElementById('setting-max-patched-packages');
  chkMaxPatched?.addEventListener('change', () => {
    if (inpMaxPatched) {
      inpMaxPatched.disabled = !chkMaxPatched.checked;
      if (chkMaxPatched.checked) {
        if (!inpMaxPatched.value || parseInt(inpMaxPatched.value, 10) <= 0) {
          inpMaxPatched.value = '3';
        }
        inpMaxPatched.focus();
      } else {
        inpMaxPatched.value = '';
      }
    }
  });

  // Email Wizard Actions
  document.getElementById('btn-open-email-wizard')?.addEventListener('click', openEmailWizard);
  document.getElementById('btn-email-wiz-close')?.addEventListener('click', closeEmailWizard);
  document.getElementById('btn-email-wiz-cancel')?.addEventListener('click', closeEmailWizard);
  document.getElementById('btn-email-wiz-next')?.addEventListener('click', emailWizNextStep);
  document.getElementById('btn-email-wiz-back')?.addEventListener('click', emailWizPrevStep);
  document.getElementById('btn-email-wiz-save')?.addEventListener('click', saveEmailWizard);
  document.getElementById('btn-email-wiz-test')?.addEventListener('click', sendTestEmailFromWizard);
  document.getElementById('btn-email-wiz-add-recipient')?.addEventListener('click', addEmailWizRecipient);
  document.getElementById('email-wiz-new-recipient')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      addEmailWizRecipient();
    }
  });
  document.getElementById('email-wiz-subject-prefix')?.addEventListener('input', updateEmailSubjectPreview);

  document.querySelectorAll('.email-preset-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const preset = btn.dataset.preset;
      applyEmailPreset(preset);
    });
  });

  // Password Visibility Toggles
  document.querySelectorAll('.btn-toggle-pwd').forEach(btn => {
    btn.addEventListener('click', () => {
      const targetId = btn.dataset.target;
      const input = document.getElementById(targetId);
      if (!input) return;
      const isPwd = input.type === 'password';
      input.type = isPwd ? 'text' : 'password';
      const icon = btn.querySelector('.material-symbols-rounded');
      if (icon) {
        icon.textContent = isPwd ? 'visibility_off' : 'visibility';
      }
    });
  });

  document.querySelectorAll('#modal-email-wizard .step-indicator').forEach((ind, idx) => {
    ind.addEventListener('click', () => {
      state.emailWizard.step = idx + 1;
      renderEmailWizardStep();
    });
  });

  document.getElementById('modal-email-wizard')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-email-wizard') closeEmailWizard();
  });
}

// ---------------------------------------------------------------------------
// Data Fetching & Dashboard Stats
// ---------------------------------------------------------------------------
async function loadAllData(isManualClick = false) {
  const btn = document.getElementById('btn-refresh-status');
  const icon = btn?.querySelector('.material-symbols-rounded');

  if (isManualClick && btn) {
    btn.disabled = true;
    if (icon) icon.style.animation = 'spin 0.8s linear infinite';
  }

  try {
    await Promise.all([loadStatus(), loadConfig(), loadSettings()]);

    // Background resolve of Morphe catalog to populate official app icons and names
    fetchMorpheCatalog().then(catalog => {
      if (catalog) {
        renderConfiguredApps();
      }
    });

    if (isManualClick) {
      checkRepoVersions(false);
      showToast('Dashboard refreshed', 'success');
    }
  } catch (err) {
    if (isManualClick) {
      showToast('Failed to refresh dashboard: ' + err.message, 'error');
    }
  } finally {
    if (isManualClick && btn) {
      setTimeout(() => {
        btn.disabled = false;
        if (icon) icon.style.animation = '';
      }, 300);
    }
  }
}

async function loadStatus() {
  try {
    const res = await fetch(`/api/status?_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error('Status load failed');
    const data = await res.json();

    const wasRunning = state.status?.is_running;
    const prevFinishedAt = state.status?.last_run?.finished_at;
    const newFinishedAt = data.last_run?.finished_at;
    const prevLastRunId = state.status?.last_run?.run_id;
    const newLastRunId = data.last_run?.run_id;

    // Detect if a run just completed while polling or in the background
    const runJustFinished = Boolean(
      (wasRunning && !data.is_running) ||
      (newFinishedAt && prevFinishedAt && newFinishedAt !== prevFinishedAt) ||
      (newLastRunId && prevLastRunId && newLastRunId !== prevLastRunId)
    );

    state.status = data;
    renderStatus(data);

    if (runJustFinished) {
      loadConfig();
      checkRepoVersions(false);
    }
  } catch (err) {
    console.warn('Could not load status:', err);
    updateStatusBadge('Offline', 'badge-danger');
  }
}

async function loadConfig() {
  try {
    const res = await fetch(`/api/config?_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error('Config load failed');
    const data = await res.json();
    state.config = data;
    state.systemArch = data.architecture || data.system?.architecture || state.systemArch || 'arm64-v8a';
    const packages = data.packages || data.apps || [];
    state.configuredApps = packages;

    const discoveredRepos = new Set();
    if (Array.isArray(data.patch_repos)) {
      data.patch_repos.forEach(r => {
        if (r && typeof r === 'string') discoveredRepos.add(r.trim());
      });
    }
    packages.forEach(pkg => {
      (pkg.repos || []).forEach(r => {
        if (r && typeof r === 'string') discoveredRepos.add(r.trim());
      });
    });
    state.globalRepos = Array.from(discoveredRepos);

    renderConfiguredApps();
    renderGlobalRepos();
  } catch (err) {
    console.error('Could not load config:', err);
    showToast('Failed to load config.yaml', 'error');
  }
}

function renderStatus(data) {
  // 1. Navigation status badge & active banner
  const viewConsoleBtn = document.getElementById('btn-view-console');
  const activeBanner = document.getElementById('active-run-banner');
  const bannerSource = document.getElementById('active-run-banner-source');

  if (data.is_running) {
    const triggerInfo = getRunTriggerInfo(data.active_run || data.active_lock);
    updateStatusBadge(triggerInfo.navBadgeText, 'badge-pulse badge-warning');
    if (viewConsoleBtn) viewConsoleBtn.classList.remove('hidden');
    if (activeBanner) {
      activeBanner.classList.remove('hidden');
      const runId = (data.active_run?.run_id || data.active_lock?.run_id || 'active');
      if (bannerSource) bannerSource.textContent = `Triggered by ${triggerInfo.label} (${runId})`;
    }
  } else {
    updateStatusBadge('Idle & Ready', 'badge-success');
    if (viewConsoleBtn) viewConsoleBtn.classList.add('hidden');
    if (activeBanner) activeBanner.classList.add('hidden');
  }

  // 2. Next scheduled run card
  const nextRun = data.next_run;
  if (nextRun) {
    document.getElementById('stat-next-run').textContent = nextRun.countdown_formatted;
    document.getElementById('stat-next-sub').textContent = `Daily at ${nextRun.schedule_time} (${nextRun.display_time})`;
  }

  // 3. Last run card
  const lastRun = data.last_run;
  const lastStatusEl = document.getElementById('stat-last-status');
  const lastSubEl = document.getElementById('stat-last-sub');
  const lastIconWrap = document.getElementById('stat-last-icon-wrap');
  const lastRunCardEl = document.getElementById('stat-card-last-run');
  const lastActionHintEl = document.getElementById('stat-last-action-hint');

  if (lastRunCardEl) {
    lastRunCardEl.title = data.is_running
      ? 'Click to open live execution console'
      : 'Click to view summary of the last run';
  }
  if (lastActionHintEl) {
    lastActionHintEl.textContent = data.is_running ? 'terminal' : 'summarize';
    lastActionHintEl.title = data.is_running ? 'Live console available' : 'Click to view run summary';
  }

  if (lastRun) {
    const isSuccess = lastRun.status === 'success';
    lastStatusEl.textContent = isSuccess ? 'Success' : 'Failed';
    lastStatusEl.style.color = isSuccess ? 'var(--color-success)' : 'var(--color-danger)';
    const durStr = lastRun.duration_formatted || formatDuration(lastRun.duration_seconds || lastRun.duration);
    lastSubEl.textContent = `Duration: ${durStr} (${lastRun.source || 'pipeline'})`;
    lastIconWrap.style.color = isSuccess ? 'var(--color-success)' : 'var(--color-danger)';
  } else {
    lastStatusEl.textContent = 'None Yet';
    lastSubEl.textContent = 'Waiting for first execution';
  }

  // 4. Patched Storage card
  const storage = data.storage;
  if (storage) {
    document.getElementById('stat-storage-size').textContent = storage.formatted_size;
    document.getElementById('stat-apk-count').textContent = `${storage.apk_count} ready APK files`;
  }

  // 5. Config totals
  const stats = data.stats;
  if (stats) {
    document.getElementById('stat-apps-count').textContent = `${stats.configured_apps} Configured`;
    document.getElementById('stat-repos-count').textContent = `${stats.connected_repos} Active Repos`;
  }

  // 6. Version Info (AutoMorph + Morphe Desktop)
  const version = data.version;
  const versionValEl = document.getElementById('site-version-val');
  if (version && versionValEl) {
    versionValEl.textContent = `v${version.version || '0.01'}`;
    const versionTagEl = document.getElementById('site-version-tag');
    if (versionTagEl && version.branch && !versionTagEl.classList.contains('has-update')) {
      versionTagEl.title = `AutoMorph v${version.version} (${version.branch}) — Click to view update details`;
    }
  }

  const morpheVersion = data.morphe_version;
  const morpheValEl = document.getElementById('morphe-version-val');
  if (morpheVersion && morpheValEl) {
    morpheValEl.textContent = morpheVersion.tag && morpheVersion.tag !== 'unknown'
      ? morpheVersion.tag
      : (morpheVersion.version && morpheVersion.version !== 'unknown' ? `v${morpheVersion.version}` : 'unknown');
  }
}

// ---------------------------------------------------------------------------
// Footer Pill & Update Management (AutoMorph + Morphe Desktop)
// ---------------------------------------------------------------------------
function applyFooterPillUpdateState(pillId, iconId, valId, currentLabel, hasUpdate, tooltipText) {
  const pill = document.getElementById(pillId);
  const icon = document.getElementById(iconId);
  const valEl = document.getElementById(valId);

  if (valEl && currentLabel) {
    valEl.textContent = currentLabel;
  }
  if (pill) {
    pill.classList.toggle('has-update', hasUpdate);
    if (tooltipText) pill.title = tooltipText;
  }
  if (icon) {
    icon.textContent = hasUpdate ? 'arrow_circle_up' : 'tag';
  }
}

async function checkAppUpdates(force = false) {
  const checkBtn = document.getElementById('btn-update-check-again');
  const checkIcon = document.getElementById('icon-update-check-again');
  const errorBox = document.getElementById('update-modal-error-box');
  const errorText = document.getElementById('update-modal-error-text');

  if (force && checkBtn) {
    checkBtn.disabled = true;
    if (checkIcon) checkIcon.style.animation = 'spin 0.8s linear infinite';
  }

  try {
    const res = await fetch(`/api/updates/check?force=${force}&_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
    const data = await res.json();
    state.updateInfo = data;

    const currentLabel = data.current_version ? `v${data.current_version}` : null;
    const latestLabel = data.latest_tag || (data.latest_version ? `v${data.latest_version}` : 'newer release');
    const hasUpdate = data.update_available === true;
    const tooltip = hasUpdate
      ? `AutoMorph update available (${latestLabel}) — Click to view update details`
      : `AutoMorph ${currentLabel || ''} (${data.branch || 'dev'}) — Click to view update details`;

    applyFooterPillUpdateState(
      'site-version-tag',
      'site-version-icon',
      'site-version-val',
      currentLabel,
      hasUpdate,
      tooltip
    );

    // Render modal if currently open
    const modal = document.getElementById('modal-docker-update');
    if (modal && modal.classList.contains('open')) {
      renderUpdateModal(data);
    }

    return data;
  } catch (err) {
    console.warn('Failed to check for updates:', err);
    if (errorBox && errorText) {
      errorText.textContent = `Couldn't reach GitHub: ${err.message || 'Network error'}`;
      errorBox.style.display = 'block';
    }
  } finally {
    if (force && checkBtn) {
      setTimeout(() => {
        checkBtn.disabled = false;
        if (checkIcon) checkIcon.style.animation = '';
      }, 500);
    }
  }
}

function openUpdateModal() {
  const modal = document.getElementById('modal-docker-update');
  if (!modal) return;
  modal.classList.add('open');

  if (state.updateInfo) {
    renderUpdateModal(state.updateInfo);
  } else {
    checkAppUpdates(false);
  }
}

function closeUpdateModal() {
  const modal = document.getElementById('modal-docker-update');
  if (modal) modal.classList.remove('open');
}

function renderUpdateModal(data) {
  if (!data) return;

  const branchBadge = document.getElementById('update-modal-branch-badge');
  const typeBadge = document.getElementById('update-modal-type-badge');
  const banner = document.getElementById('update-modal-banner');
  const bannerIcon = document.getElementById('update-modal-banner-icon');
  const bannerText = document.getElementById('update-modal-banner-text');

  const currentBuild = document.getElementById('update-modal-current-build');
  const currentSha = document.getElementById('update-modal-current-sha');
  const latestBuild = document.getElementById('update-modal-latest-build');
  const latestSha = document.getElementById('update-modal-latest-sha');

  const releaseTitle = document.getElementById('update-modal-release-title');
  const releaseNotes = document.getElementById('update-modal-commit-msg');
  const commitLink = document.getElementById('update-modal-commit-link');
  const publishedAt = document.getElementById('update-modal-published-at');
  const checkedAt = document.getElementById('update-modal-checked-at');

  const errorBox = document.getElementById('update-modal-error-box');
  const errorText = document.getElementById('update-modal-error-text');

  // Branch & Type badge (textContent only)
  if (branchBadge) branchBadge.textContent = data.branch || 'dev';
  if (typeBadge) {
    if (data.is_prerelease) {
      typeBadge.textContent = 'Pre-release';
      typeBadge.className = 'badge badge-warning';
      typeBadge.classList.remove('hidden');
    } else if (data.latest_tag || data.latest_version) {
      typeBadge.textContent = 'Stable';
      typeBadge.className = 'badge badge-success';
      typeBadge.classList.remove('hidden');
    } else {
      typeBadge.classList.add('hidden');
    }
  }

  // Current build info
  if (currentBuild) {
    currentBuild.textContent = data.current_tag || (data.current_version ? `v${data.current_version}` : '—');
  }
  if (currentSha) {
    currentSha.textContent = data.current_commit ? `sha: ${data.current_commit}` : (data.current_tag || '—');
  }

  // Latest published info
  if (latestBuild) {
    latestBuild.textContent = data.latest_tag || (data.latest_version ? `v${data.latest_version}` : '—');
  }
  if (latestSha) {
    latestSha.textContent = data.is_prerelease ? 'Pre-release Channel' : 'Stable Channel';
  }

  // Release title and notes rendered strictly via textContent
  if (releaseTitle) {
    releaseTitle.textContent = data.release_name || 'Release Overview';
  }
  if (releaseNotes) {
    releaseNotes.textContent = data.release_notes || 'No release notes provided.';
  }

  // URL validation
  if (commitLink) {
    const relUrl = data.release_url;
    if (typeof relUrl === 'string' && relUrl.startsWith('https://github.com/')) {
      commitLink.href = relUrl;
      commitLink.style.display = 'inline-flex';
    } else {
      commitLink.removeAttribute('href');
      commitLink.style.display = 'none';
    }
  }

  // Timestamps
  if (publishedAt) {
    publishedAt.textContent = data.published_at ? `Published: ${new Date(data.published_at).toLocaleString()}` : '';
  }
  if (checkedAt) {
    checkedAt.textContent = data.checked_at ? `Checked: ${new Date(data.checked_at).toLocaleTimeString()}` : 'Checked: Just now';
  }

  // Banner status
  if (banner && bannerText && bannerIcon) {
    if (data.update_available === true) {
      banner.style.background = 'rgba(245, 158, 11, 0.1)';
      banner.style.borderColor = 'rgba(245, 158, 11, 0.3)';
      banner.style.color = 'var(--color-warning)';
      bannerIcon.textContent = 'new_releases';
      const label = data.latest_tag || data.latest_version || 'new';
      bannerText.textContent = `A new release (${label}) is published and ready to pull!`;
    } else if (data.update_available === false) {
      banner.style.background = 'rgba(16, 185, 129, 0.1)';
      banner.style.borderColor = 'rgba(16, 185, 129, 0.3)';
      banner.style.color = 'var(--color-success)';
      bannerIcon.textContent = 'check_circle';
      bannerText.textContent = `Your container is running the latest release for the ${data.branch || 'active'} track.`;
    } else {
      banner.style.background = 'rgba(56, 189, 248, 0.1)';
      banner.style.borderColor = 'rgba(56, 189, 248, 0.3)';
      banner.style.color = 'var(--primary-cyan)';
      bannerIcon.textContent = 'info';
      bannerText.textContent = data.message || 'No release updates found.';
    }
  }

  // Error / Cooldown box
  if (errorBox && errorText) {
    if (data.cooldown) {
      errorText.textContent = `Checked recently. Please wait ${data.cooldown_remaining || 60}s before checking again.`;
      errorBox.style.background = 'rgba(245, 158, 11, 0.1)';
      errorBox.style.borderColor = 'rgba(245, 158, 11, 0.3)';
      errorBox.style.color = 'var(--color-warning)';
      errorBox.style.display = 'block';
    } else if (data.error) {
      errorText.textContent = data.error;
      errorBox.style.background = 'rgba(239, 68, 68, 0.1)';
      errorBox.style.borderColor = 'rgba(239, 68, 68, 0.3)';
      errorBox.style.color = 'var(--color-danger)';
      errorBox.style.display = 'block';
    } else {
      errorBox.style.display = 'none';
    }
  }
}

// ---------------------------------------------------------------------------
// Morphe Desktop Update Management
// ---------------------------------------------------------------------------
async function checkMorpheUpdates(force = false) {
  const checkBtn = document.getElementById('btn-morphe-check-again');
  const checkIcon = document.getElementById('icon-morphe-check-again');
  const errorBox = document.getElementById('morphe-modal-error-box');
  const errorText = document.getElementById('morphe-modal-error-text');

  if (force && checkBtn) {
    checkBtn.disabled = true;
    if (checkIcon) checkIcon.style.animation = 'spin 0.8s linear infinite';
  }

  try {
    const res = await fetch(`/api/morphe/check?force=${force}&_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
    const data = await res.json();
    state.morpheUpdateInfo = data;

    const currentLabel = data.current_tag && data.current_tag !== 'unknown'
      ? data.current_tag
      : (data.current_version && data.current_version !== 'unknown' ? `v${data.current_version}` : null);
    const latestLabel = data.latest_tag || (data.latest_version ? `v${data.latest_version}` : 'newer release');
    const hasUpdate = data.update_available === true;
    const tooltip = hasUpdate
      ? `Morphe Desktop update available (${latestLabel}) — Click to view update details`
      : `Morphe Desktop ${currentLabel || ''} — Click to view update details`;

    applyFooterPillUpdateState(
      'morphe-version-tag',
      'morphe-version-icon',
      'morphe-version-val',
      currentLabel,
      hasUpdate,
      tooltip
    );

    const modal = document.getElementById('modal-morphe-update');
    if (modal && modal.classList.contains('open')) {
      renderMorpheUpdateModal(data);
    }

    return data;
  } catch (err) {
    console.warn('Failed to check Morphe Desktop updates:', err);
    if (errorBox && errorText) {
      errorText.textContent = `Couldn't reach GitHub: ${err.message || 'Network error'}`;
      errorBox.style.display = 'block';
    }
  } finally {
    if (force && checkBtn) {
      setTimeout(() => {
        checkBtn.disabled = false;
        if (checkIcon) checkIcon.style.animation = '';
      }, 500);
    }
  }
}

function openMorpheUpdateModal() {
  const modal = document.getElementById('modal-morphe-update');
  if (!modal) return;
  modal.classList.add('open');

  if (state.morpheUpdateInfo) {
    renderMorpheUpdateModal(state.morpheUpdateInfo);
  } else {
    checkMorpheUpdates(false);
  }
}

function closeMorpheUpdateModal() {
  const modal = document.getElementById('modal-morphe-update');
  if (modal) modal.classList.remove('open');
}

function formatByteSize(bytes) {
  if (!bytes || isNaN(bytes)) return '';
  const mb = Number(bytes) / (1024 * 1024);
  return `${mb.toFixed(1)} MB`;
}

function renderMorpheUpdateModal(data) {
  if (!data) return;

  const banner = document.getElementById('morphe-modal-banner');
  const bannerIcon = document.getElementById('morphe-modal-banner-icon');
  const bannerText = document.getElementById('morphe-modal-banner-text');

  const currentVer = document.getElementById('morphe-modal-current-ver');
  const currentFile = document.getElementById('morphe-modal-current-file');
  const latestVer = document.getElementById('morphe-modal-latest-ver');
  const latestAsset = document.getElementById('morphe-modal-latest-asset');

  const releaseTitle = document.getElementById('morphe-modal-release-title');
  const releaseNotes = document.getElementById('morphe-modal-release-notes');
  const releaseLink = document.getElementById('morphe-modal-release-link');
  const publishedAt = document.getElementById('morphe-modal-published-at');
  const checkedAt = document.getElementById('morphe-modal-checked-at');

  const installBtn = document.getElementById('btn-morphe-install-update');
  const installText = document.getElementById('text-morphe-install');
  const errorBox = document.getElementById('morphe-modal-error-box');
  const errorText = document.getElementById('morphe-modal-error-text');

  if (currentVer) {
    currentVer.textContent = data.current_tag || (data.current_version ? `v${data.current_version}` : '—');
  }
  if (currentFile) {
    currentFile.textContent = data.current_filename || 'tools/morphe.jar';
  }
  if (latestVer) {
    latestVer.textContent = data.latest_tag || (data.latest_version ? `v${data.latest_version}` : '—');
  }
  if (latestAsset) {
    const sizeText = data.asset_size ? ` (${formatByteSize(data.asset_size)})` : '';
    latestAsset.textContent = data.asset_name ? `${data.asset_name}${sizeText}` : 'Stable Channel';
  }

  if (releaseTitle) releaseTitle.textContent = data.release_name || 'Release Overview';
  if (releaseNotes) releaseNotes.textContent = data.release_notes || 'No release notes provided.';

  if (releaseLink) {
    const relUrl = data.release_url;
    if (typeof relUrl === 'string' && relUrl.startsWith('https://github.com/')) {
      releaseLink.href = relUrl;
      releaseLink.style.display = 'inline-flex';
    } else {
      releaseLink.removeAttribute('href');
      releaseLink.style.display = 'none';
    }
  }

  if (publishedAt) {
    publishedAt.textContent = data.published_at ? `Published: ${new Date(data.published_at).toLocaleString()}` : '';
  }
  if (checkedAt) {
    checkedAt.textContent = data.checked_at ? `Checked: ${new Date(data.checked_at).toLocaleTimeString()}` : 'Checked: Just now';
  }

  if (banner && bannerText && bannerIcon) {
    if (data.update_available === true) {
      banner.style.background = 'rgba(245, 158, 11, 0.1)';
      banner.style.borderColor = 'rgba(245, 158, 11, 0.3)';
      banner.style.color = 'var(--color-warning)';
      bannerIcon.textContent = 'new_releases';
      const label = data.latest_tag || data.latest_version || 'new';
      bannerText.textContent = `A newer stable Morphe Desktop release (${label}) is available.`;
    } else if (data.update_available === false) {
      banner.style.background = 'rgba(16, 185, 129, 0.1)';
      banner.style.borderColor = 'rgba(16, 185, 129, 0.3)';
      banner.style.color = 'var(--color-success)';
      bannerIcon.textContent = 'check_circle';
      bannerText.textContent = 'Morphe Desktop is running the latest stable release.';
    } else {
      banner.style.background = 'rgba(56, 189, 248, 0.1)';
      banner.style.borderColor = 'rgba(56, 189, 248, 0.3)';
      banner.style.color = 'var(--primary-cyan)';
      bannerIcon.textContent = 'info';
      bannerText.textContent = data.error ? 'Unable to verify latest Morphe Desktop release.' : 'No Morphe Desktop release info found.';
    }
  }

  const canInstall = data.update_available === true && Boolean(data.asset_url);
  if (installBtn && installText && !state.morpheUpdating) {
    const targetTag = data.latest_tag || (data.latest_version ? `v${data.latest_version}` : 'Latest');
    installText.textContent = `Update to ${targetTag}`;
    installBtn.disabled = !canInstall;
    if (canInstall) {
      installBtn.classList.remove('hidden');
      installBtn.style.display = 'inline-flex';
    } else {
      installBtn.classList.add('hidden');
      installBtn.style.display = 'none';
    }
  }

  if (errorBox && errorText) {
    if (data.cooldown) {
      errorText.textContent = `Checked recently. Please wait ${data.cooldown_remaining || 60}s before checking again.`;
      errorBox.style.background = 'rgba(245, 158, 11, 0.1)';
      errorBox.style.borderColor = 'rgba(245, 158, 11, 0.3)';
      errorBox.style.color = 'var(--color-warning)';
      errorBox.style.display = 'block';
    } else if (data.error) {
      errorText.textContent = data.error;
      errorBox.style.background = 'rgba(239, 68, 68, 0.1)';
      errorBox.style.borderColor = 'rgba(239, 68, 68, 0.3)';
      errorBox.style.color = 'var(--color-danger)';
      errorBox.style.display = 'block';
    } else {
      errorBox.style.display = 'none';
    }
  }
}

async function installMorpheUpdate() {
  if (state.morpheUpdating) return;

  const installBtn = document.getElementById('btn-morphe-install-update');
  const installIcon = document.getElementById('icon-morphe-install');
  const installText = document.getElementById('text-morphe-install');
  const checkAgainBtn = document.getElementById('btn-morphe-check-again');
  const errorBox = document.getElementById('morphe-modal-error-box');
  const errorText = document.getElementById('morphe-modal-error-text');

  state.morpheUpdating = true;
  if (installBtn) installBtn.disabled = true;
  if (checkAgainBtn) checkAgainBtn.disabled = true;
  if (installIcon) {
    installIcon.textContent = 'sync';
    installIcon.style.animation = 'spin 0.8s linear infinite';
  }
  if (installText) installText.textContent = 'Downloading & verifying...';
  if (errorBox) errorBox.style.display = 'none';

  try {
    const res = await fetch('/api/morphe/update', { method: 'POST' });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(payload.detail || `Server returned HTTP ${res.status}`);
    }

    if (payload.version_info) {
      state.morpheUpdateInfo = payload.version_info;
      const currentLabel = payload.version_info.current_tag || null;
      applyFooterPillUpdateState(
        'morphe-version-tag',
        'morphe-version-icon',
        'morphe-version-val',
        currentLabel,
        payload.version_info.update_available === true,
        `Morphe Desktop ${currentLabel || ''} — Click to view update details`
      );
      renderMorpheUpdateModal(payload.version_info);
    } else {
      await checkMorpheUpdates(false);
    }

    await loadStatus();
    showToast(payload.message || 'Morphe Desktop updated successfully.', 'success');
  } catch (err) {
    const msg = err.message || 'Failed to update Morphe Desktop.';
    if (errorBox && errorText) {
      errorText.textContent = msg;
      errorBox.style.background = 'rgba(239, 68, 68, 0.1)';
      errorBox.style.borderColor = 'rgba(239, 68, 68, 0.3)';
      errorBox.style.color = 'var(--color-danger)';
      errorBox.style.display = 'block';
    }
    showToast(msg, 'error');
  } finally {
    state.morpheUpdating = false;
    if (checkAgainBtn) checkAgainBtn.disabled = false;
    if (installIcon) {
      installIcon.textContent = 'download';
      installIcon.style.animation = '';
    }
    if (state.morpheUpdateInfo) {
      renderMorpheUpdateModal(state.morpheUpdateInfo);
    }
  }
}

function updateStatusBadge(text, className) {
  const badge = document.getElementById('status-badge');
  const badgeText = document.getElementById('status-badge-text');
  if (badge && badgeText) {
    badge.className = `badge ${className}`;
    badgeText.textContent = text;
  }
}

// ---------------------------------------------------------------------------
// Tabs Switching
// ---------------------------------------------------------------------------
function switchTab(tabName, targetPath = null) {
  state.activeTab = tabName;
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tab === tabName);
  });

  document.getElementById('tab-content-apps')?.classList.toggle('hidden', tabName !== 'apps');
  document.getElementById('tab-content-repos')?.classList.toggle('hidden', tabName !== 'repos');
  document.getElementById('tab-content-settings')?.classList.toggle('hidden', tabName !== 'settings');
  document.getElementById('tab-content-files')?.classList.toggle('hidden', tabName !== 'files');

  document.getElementById('apps-search-wrap')?.classList.toggle('hidden', tabName !== 'apps');

  if (tabName === 'files') {
    const pathToLoad = targetPath !== null ? targetPath : '';
    loadFiles(pathToLoad);
  } else {
    if (tabName === 'repos' && !state.repoVersions && !state.repoVersionsLoading) {
      checkRepoVersions(false);
    }
    if (window.location.hash.startsWith('#files') || window.location.hash.startsWith('#/files')) {
      history.replaceState(null, '', window.location.pathname + window.location.search);
    }
  }
}

// ---------------------------------------------------------------------------
// Configured Applications View & Helpers
// ---------------------------------------------------------------------------
function getAppDisplayName(pkg) {
  if (!pkg) return '';
  const configured = (state.configuredApps || []).find(a => a.package === pkg);
  if (configured && configured.name) return configured.name;

  if (typeof morpheCatalogData !== 'undefined' && morpheCatalogData && morpheCatalogData[pkg]?.name) {
    return morpheCatalogData[pkg].name;
  }

  return getFallbackAppName(pkg);
}

function getRunTriggerInfo(runOrLock) {
  if (!runOrLock) {
    return {
      source: 'manual',
      package: null,
      appName: '',
      label: 'Manual (All Apps)',
      shortLabel: 'All Apps',
      navBadgeText: 'Patching Active: All Apps',
      consoleBadgeText: 'Trigger: All Apps (Manual)',
    };
  }

  let source = runOrLock.source || 'manual';
  let pkg = runOrLock.package || null;

  // Handle composite source string like "manual:com.duolingo"
  if (typeof source === 'string' && source.includes(':') && !pkg) {
    const parts = source.split(':');
    source = parts[0];
    pkg = parts.slice(1).join(':');
  }

  let appName = '';
  if (pkg) {
    appName = getAppDisplayName(pkg);
  }

  let label = '';
  let shortLabel = '';
  let navBadgeText = '';
  let consoleBadgeText = '';

  if (pkg) {
    const targetName = appName || pkg;
    label = `Manual (${targetName})`;
    shortLabel = targetName;
    navBadgeText = `Patching Active: ${targetName}`;
    consoleBadgeText = `Trigger: ${targetName}`;
  } else if (source === 'scheduler') {
    label = 'Scheduled (All Apps)';
    shortLabel = 'Scheduled';
    navBadgeText = 'Scheduled Run: All Apps';
    consoleBadgeText = 'Trigger: Scheduled (All Apps)';
  } else {
    label = 'Manual (All Apps)';
    shortLabel = 'All Apps';
    navBadgeText = 'Patching Active: All Apps';
    consoleBadgeText = 'Trigger: All Apps (Manual)';
  }

  return {
    source,
    package: pkg,
    appName,
    label,
    shortLabel,
    navBadgeText,
    consoleBadgeText,
  };
}

function getFallbackAppName(pkg) {
  if (!pkg) return 'Unknown App';
  const parts = pkg.split('.').filter(p => !['com', 'org', 'net', 'io', 'app', 'android', 'mobile'].includes(p.toLowerCase()));
  if (parts.length > 0) {
    const main = parts[parts.length - 1];
    return main.charAt(0).toUpperCase() + main.slice(1);
  }
  const allParts = pkg.split('.');
  const last = allParts[allParts.length - 1] || pkg;
  return last.charAt(0).toUpperCase() + last.slice(1);
}

function cleanPatchErrorMessage(rawReason) {
  if (!rawReason) return { summary: 'Patch failed during execution', stack: '' };

  const text = String(rawReason).trim();
  const rawLines = text.split(/\r?\n/).map(l => l.trim()).filter(Boolean);

  if (rawLines.length === 0) {
    return { summary: 'Unknown patch failure', stack: '' };
  }

  let firstLine = rawLines[0];

  // Strip Java/Kotlin exception class prefixes like "app.morphe.patcher.patch.PatchException: "
  let cleaned = firstLine.replace(/^[a-zA-Z0-9_$.]+(?:Exception|Error):\s*/i, '');

  // Clean fingerprint paths:
  // "Failed to match the fingerprint: app.morphe.patches.reddit.layout.screenshotpopup.RedditScreenshotTriggerSharingList" -> "Fingerprint mismatch: RedditScreenshotTriggerSharingList"
  if (/fingerprint/i.test(cleaned)) {
    const fpMatch = cleaned.match(/fingerprint:\s*([a-zA-Z0-9_$.]+)/i);
    if (fpMatch) {
      const parts = fpMatch[1].split('.');
      const shortName = parts[parts.length - 1];
      cleaned = `Fingerprint mismatch: ${shortName}`;
    }
  }

  // Detect stack frames
  const hasStack = rawLines.length > 1 || rawLines.some(l => l.startsWith('at ') || l.includes('.kt:') || l.includes('.java:'));
  const fullStack = hasStack ? rawLines.join('\n') : '';

  return {
    summary: cleaned || firstLine,
    stack: fullStack
  };
}

function getPatchName(p) {
  if (!p) return 'Patch';
  if (typeof p === 'string') return p;
  const raw = p.name || p.patch || p.patchName || p.patch_name || p.title || p.id;
  if (raw && typeof raw === 'object') {
    return raw.name || raw.title || 'Patch';
  }
  return raw ? String(raw).trim() : 'Patch';
}

function resolvePatchDisplayName(p, reason) {
  let name = getPatchName(p);
  if (!name || name.toLowerCase() === 'patch' || name.toLowerCase() === 'unknown' || name.toLowerCase() === 'failed patch') {
    if (reason) {
      const fpMatch = String(reason).match(/([a-zA-Z0-9_]+)Fingerprint/);
      if (fpMatch) {
        name = fpMatch[1].replace(/([a-z])([A-Z])/g, '$1 $2');
      } else {
        const patchMatch = String(reason).match(/patches\.[a-zA-Z0-9_.]+\.([a-zA-Z0-9_]+?)(?:Patch)?(?:\s|$|:|\()/);
        if (patchMatch) {
          name = patchMatch[1].replace(/([a-z])([A-Z])/g, '$1 $2');
        }
      }
    }
  }
  return name || 'Patch';
}

function resolvePatchOwner(p, patchOwnersMap) {
  if (p && typeof p === 'object' && p.owner) {
    return cleanRepoSlug(p.owner).split('/')[0];
  }
  const name = typeof p === 'string' ? p : getPatchName(p);
  if (patchOwnersMap && patchOwnersMap[name]) {
    return cleanRepoSlug(patchOwnersMap[name]).split('/')[0];
  }
  return '';
}

function formatPatchOwnerChip(owner) {
  if (!owner) return '';
  const url = formatRepoUrl(owner);
  return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="drawer-patch-owner-chip clickable" title="Repository Owner: ${escapeHtml(owner)} (Click to open)" onclick="event.stopPropagation()"><span class="material-symbols-rounded" style="font-size: 11px;">person</span> ${escapeHtml(owner)}</a>`;
}

function renderAttemptCard(att, idx, totalAttempts, patchOwnersMap) {
  const attNum = att.attempt_number || (idx + 1);
  const ver = att.version || 'target';
  const stratNum = att.strategy || att.run || 1;
  const stratName = att.strategy_name || (stratNum === 1 ? 'Strategy 1 (All Repos)' : 'Strategy 2 (Version-Compatible)');
  const stage = att.stage || 'Morphe Patching';
  const status = att.status || 'failed';

  let statusBadge = '';
  if (status === 'success') {
    statusBadge = `<span class="badge badge-success" style="font-size: 0.6875rem;"><span class="material-symbols-rounded" style="font-size: 11px;">check_circle</span> Built</span>`;
  } else if (status === 'partial') {
    statusBadge = `<span class="badge badge-warning" style="font-size: 0.6875rem;"><span class="material-symbols-rounded" style="font-size: 11px;">warning</span> Partial</span>`;
  } else {
    statusBadge = `<span class="badge badge-danger" style="font-size: 0.6875rem;"><span class="material-symbols-rounded" style="font-size: 11px;">error</span> Failed</span>`;
  }

  const appliedPatches = att.applied_patches || [];
  const failedPatches = att.failed_patches || [];
  const repos = att.repos || [];

  const appliedHtml = appliedPatches.map(p => {
    const pName = resolvePatchDisplayName(p, '');
    const pOwner = resolvePatchOwner(p, patchOwnersMap);
    const ownerChip = formatPatchOwnerChip(pOwner);
    const optsHtml = typeof p === 'object' && p.options ? formatPatchOptions(p.options) : '';
    return `
      <div class="drawer-patch-item">
        <div class="drawer-patch-head">
          <span class="material-symbols-rounded" style="font-size: 13px; color: var(--color-success); flex-shrink: 0;">check</span>
          <span>${escapeHtml(pName)}</span>
          ${ownerChip}
          ${optsHtml}
        </div>
      </div>
    `;
  }).join('');

  let reposHtml = '';
  if (repos.length > 0) {
    reposHtml = `<div class="attempt-repos-meta"><span class="material-symbols-rounded" style="font-size: 12px;">source</span> Repos: ${repos.map(r => escapeHtml(cleanRepoSlug(r))).join(', ')}</div>`;
  }

  let failureBoxHtml = '';
  if (status !== 'success') {
    const rawReason = att.reason || (failedPatches.length ? failedPatches.map(p => typeof p === 'object' ? (p.reason || p.name) : p).join('; ') : 'Patching failed');
    const err = cleanPatchErrorMessage(rawReason);
    failureBoxHtml = `
      <div class="diag-reason" style="margin-top: 4px; font-size: 0.75rem; color: #fca5a5; background: rgba(239, 68, 68, 0.08); border: 1px solid rgba(239, 68, 68, 0.2); border-radius: 4px; padding: 6px 8px;">
        <div style="display: flex; align-items: flex-start; gap: 4px;">
          <span class="material-symbols-rounded" style="font-size: 14px; color: var(--color-danger); flex-shrink: 0; margin-top: 1px;">close</span>
          <span style="font-weight: 500;">${escapeHtml(err.summary || rawReason)}</span>
        </div>
        ${err.stack ? `<details class="stacktrace-details" style="margin-top: 4px;"><summary style="font-size: 0.6875rem; color: var(--text-dim); cursor: pointer;">View stack trace ▾</summary><pre class="stacktrace-pre" style="font-size: 0.6875rem; margin-top: 4px;">${escapeHtml(err.stack)}</pre></details>` : ''}
      </div>
    `;
  }

  return `
    <div class="drawer-attempt-card attempt-${status}">
      <div class="drawer-attempt-head">
        <div class="attempt-title-row">
          <span class="attempt-num">Attempt ${attNum}${totalAttempts > 1 ? ` of ${totalAttempts}` : ''}</span>
          <span class="attempt-ver">v${escapeHtml(ver)}</span>
          <span class="attempt-strat" title="${escapeHtml(stratName)}">${escapeHtml(stratName)}</span>
          ${stage !== 'Morphe Patching' ? `<span class="attempt-strat" style="opacity: 0.85;">${escapeHtml(stage)}</span>` : ''}
        </div>
        <div>${statusBadge}</div>
      </div>
      ${reposHtml}
      ${failureBoxHtml}
      ${appliedHtml ? `<div class="drawer-patch-list" style="margin-top: 4px; margin-bottom: 4px;">${appliedHtml}</div>` : ''}
    </div>
  `;
}

function formatPatchOptions(options) {
  if (!options || !Array.isArray(options) || options.length === 0) return '';
  const count = options.length;
  const fullText = options.map(o => `${o.key}: ${o.value}`).join(', ');
  if (count <= 2 && fullText.length < 35) {
    return `<span class="drawer-patch-opt" title="${escapeHtml(fullText)}">${escapeHtml(fullText)}</span>`;
  }
  return `<span class="drawer-patch-opt" title="${escapeHtml(fullText)}">${count} options</span>`;
}

function renderDrawerReposSection(repos) {
  const cleanRepos = Array.isArray(repos) ? repos : [];
  if (cleanRepos.length === 0) {
    return `
      <div class="drawer-section-title">Configured Repositories (0)</div>
      <div class="drawer-repo-list">
        <div style="font-size: 0.8125rem; color: var(--text-muted); padding: 4px 0;">No patch repositories configured for this application.</div>
      </div>
    `;
  }
  const items = cleanRepos.map(r => {
    const url = formatRepoUrl(r);
    return `
      <div class="drawer-repo-item">
        <span class="material-symbols-rounded" style="font-size: 13px; color: var(--primary-cyan);">source</span>
        <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="drawer-repo-link" title="${escapeHtml(url)}" onclick="event.stopPropagation()">
          <span>${escapeHtml(cleanRepoSlug(r))}</span>
          <span class="material-symbols-rounded" style="font-size: 11px; opacity: 0.7;">open_in_new</span>
        </a>
      </div>
    `;
  });

  return `
    <div class="drawer-section-title">Configured Repositories (${cleanRepos.length})</div>
    <div class="drawer-repo-list">
      ${items.join('')}
    </div>
  `;
}

function renderConfiguredApps() {
  const container = document.getElementById('apps-container');
  if (!container) return;

  // Preserve any currently opened drawer IDs before re-rendering
  const openDrawers = new Set(
    Array.from(container.querySelectorAll('.patch-drawer.open'))
      .map(el => el.id.replace('drawer-', ''))
      .filter(Boolean)
  );

  const totalCount = state.configuredApps.length;
  const activeCount = state.configuredApps.filter(a => a.enabled).length;
  const disabledCount = state.configuredApps.filter(a => !a.enabled).length;

  const countAllEl = document.getElementById('count-all');
  const countActiveEl = document.getElementById('count-active');
  const countDisabledEl = document.getElementById('count-disabled');
  if (countAllEl) countAllEl.textContent = totalCount;
  if (countActiveEl) countActiveEl.textContent = activeCount;
  if (countDisabledEl) countDisabledEl.textContent = disabledCount;

  const apps = state.configuredApps.filter(app => {
    // 1. App filter tab (all / active / disabled)
    if (state.appFilter === 'active' && !app.enabled) return false;
    if (state.appFilter === 'disabled' && app.enabled) return false;

    // 2. Search query filter
    if (!state.activeSearch) return true;
    const pkg = (app.package || app.package_name || '').toLowerCase();
    const catalogItem = (morpheCatalogData && morpheCatalogData[app.package || app.package_name]) ? morpheCatalogData[app.package || app.package_name] : null;
    const name = (catalogItem?.name || getFallbackAppName(app.package || app.package_name)).toLowerCase();
    return pkg.includes(state.activeSearch) || name.includes(state.activeSearch);
  });

  if (apps.length === 0) {
    let emptyMsg = 'No applications configured in config.yaml yet.';
    if (state.activeSearch) {
      emptyMsg = 'No apps match your search filter.';
    } else if (state.appFilter === 'active') {
      emptyMsg = 'No apps currently active for next run.';
    } else if (state.appFilter === 'disabled') {
      emptyMsg = 'No apps currently disabled.';
    }

    container.innerHTML = `
      <div style="grid-column: 1/-1; text-align: center; padding: 60px 20px; background: var(--bg-surface); border: 1px dashed var(--border-subtle); border-radius: var(--radius-lg);">
        <span class="material-symbols-rounded" style="font-size: 48px; color: var(--text-dim);">search_off</span>
        <h3 style="margin-top: 12px; font-family: var(--font-display);">No Applications Found</h3>
        <p style="color: var(--text-muted); font-size: 0.875rem; margin-top: 4px;">${emptyMsg}</p>
        <button onclick="openAddPackageWizard()" class="btn btn-primary btn-sm" style="margin-top: 16px;">
          <span class="material-symbols-rounded">add</span>
          <span>Add Application</span>
        </button>
      </div>
    `;
    return;
  }

  container.innerHTML = apps.map(app => {
    const pkg = app.package || app.package_name;
    const isEnabled = app.enabled !== false;
    const repos = app.repos || [];
    const aliases = app.patch_aliases || [];
    const lastRes = app.last_result;

    // Official app name & icon from Morphe catalog (or intelligent fallback)
    const catalogItem = (morpheCatalogData && morpheCatalogData[pkg]) ? morpheCatalogData[pkg] : null;
    const friendlyName = catalogItem?.name || getFallbackAppName(pkg);
    const iconUrl = catalogItem?.icon_url;

    const avatarHtml = iconUrl
      ? `<img src="${iconUrl}" alt="${escapeHtml(friendlyName)}" onerror="this.onerror=null; this.parentElement.innerHTML='<span class=\\'material-symbols-rounded\\' style=\\'font-size: 26px;\\'>android</span>'">`
      : `<span class="material-symbols-rounded" style="font-size: 26px;">android</span>`;

    // 1. Clean Front Summary Chips for Repositories (Clickable links to repositories)
    const repoChannels = app.repo_channels || {};
    const renderRepoChip = (r) => {
      const rUrl = formatRepoUrl(r);
      const isPre = repoChannels[r] === 'pre-release';
      const preTag = isPre ? `<span style="font-size: 0.65rem; font-weight: 700; opacity: 0.85; margin-left: 2px;">(pre)</span>` : '';
      return `<a href="${escapeHtml(rUrl)}" target="_blank" rel="noopener noreferrer" class="meta-chip repo clickable" title="Open repository: ${escapeHtml(rUrl)}${isPre ? ' (pre-release)' : ''}" onclick="event.stopPropagation()"><span class="material-symbols-rounded" style="font-size: 13px;">source</span> ${escapeHtml(cleanRepoSlug(r))}${preTag}</a>`;
    };
    let repoSummaryChip = '';
    if (repos.length === 0) {
      repoSummaryChip = `<span class="meta-chip" title="Uses no configured patch repositories"><span class="material-symbols-rounded" style="font-size: 13px;">public_off</span> No Repos</span>`;
    } else if (repos.length <= 2) {
      repoSummaryChip = repos.map(renderRepoChip).join('');
    } else {
      const firstTwo = repos.slice(0, 2).map(renderRepoChip).join('');
      repoSummaryChip = `${firstTwo}<span class="meta-chip clickable" style="cursor: pointer;" title="View all ${repos.length} repositories in details drawer" onclick="event.stopPropagation(); togglePatchDrawer('${pkg}')">+${repos.length - 2} more</span>`;
    }

    const aliasChip = aliases.length > 0
      ? `<span class="meta-chip alias" title="Configured patch aliases"><span class="material-symbols-rounded" style="font-size: 13px;">alt_route</span> ${aliases.length} ${aliases.length === 1 ? 'Alias' : 'Aliases'}</span>`
      : '';

    const sysArch = state.systemArch || 'arm64-v8a';
    const appArch = app.override_arch || app.architecture || sysArch;
    const isCustomArch = Boolean(app.override_arch && app.override_arch !== sysArch);

    const archChip = `
      <span class="meta-chip global" title="${isCustomArch ? 'Custom architecture for this package: ' + escapeHtml(appArch) : 'Inherits system architecture: ' + escapeHtml(appArch)}">
        <span class="material-symbols-rounded" style="font-size: 13px;">memory</span>
        <span>${escapeHtml(appArch)}</span>
      </span>
    `;

    // 2. Status Row & Drawer Content
    let statusRowHtml = '';
    let drawerHtml = '';

    if (lastRes) {
      const attemptsList = lastRes.attempts || [];
      const hasMultiAttempts = attemptsList.length > 1 || (lastRes.total_attempts || 0) > 1;
      let attemptBadgeHtml = '';
      if (hasMultiAttempts) {
        const total = lastRes.total_attempts || attemptsList.length;
        const stratWon = lastRes.winning_strategy || (attemptsList.find(a => a.status === 'success')?.strategy) || null;
        const stratText = stratWon ? ` • Strategy ${stratWon}` : '';
        attemptBadgeHtml = `<span class="badge-attempt-count" title="${total} attempts recorded across strategies for this package"><span class="material-symbols-rounded" style="font-size: 11px;">layers</span> ${total} Attempts${stratText}</span>`;
      }

      if (lastRes.is_pipeline_failure) {
        // Pipeline failed before reaching patching (e.g. Download, APKPure, Options)
        statusRowHtml = `
          <div class="app-status-row" onclick="togglePatchDrawer('${pkg}')" title="Click to view failure diagnostics">
            <div class="app-status-badges">
              <span class="badge-version">v${escapeHtml(lastRes.version || 'target')}</span>
              <span class="badge badge-danger" style="font-size: 0.75rem;"><span class="material-symbols-rounded" style="font-size: 13px;">error</span> ${escapeHtml(lastRes.failure_stage || 'Pipeline Failed')}</span>
              ${attemptBadgeHtml}
            </div>
            <button class="patch-count-btn" id="drawer-btn-${pkg}" onclick="event.stopPropagation(); togglePatchDrawer('${pkg}')">
              <span class="count-failed">Diagnostics ▾</span>
            </button>
          </div>
        `;

        let attemptsDetailHtml = '';
        if (hasMultiAttempts) {
          attemptsDetailHtml = `
            <div class="drawer-section-title">Failed Attempts (${attemptsList.length})</div>
            <div class="drawer-attempts-container">
              ${attemptsList.map((att, idx) => renderAttemptCard(att, idx, attemptsList.length, lastRes.patch_owners)).join('')}
            </div>
          `;
        } else {
          const attemptsHtml = attemptsList.map(att => {
            const v = att.version || att.target_version || 'target';
            const st = att.stage || 'Pipeline';
            const r = att.reason || 'Failed';
            return `<div class="diag-attempt-item"><span style="color: var(--primary-cyan); font-weight: 600;">v${escapeHtml(v)}</span> <span>${escapeHtml(st)}:</span> <span style="color: #fca5a5;">${escapeHtml(r)}</span></div>`;
          }).join('');

          attemptsDetailHtml = `
            <div class="diag-box">
              <div class="diag-title">
                <span class="material-symbols-rounded" style="font-size: 14px;">report_problem</span>
                <span>Pipeline Failure Diagnostics</span>
              </div>
              <div class="diag-reason">${escapeHtml(lastRes.failure_reason || 'Unknown error occurred in pipeline')}</div>
              ${attemptsHtml ? `<div class="diag-attempts">${attemptsHtml}</div>` : ''}
            </div>
          `;
        }

        drawerHtml = `
          <div class="patch-drawer" id="drawer-${pkg}">
            ${attemptsDetailHtml}

            ${renderDrawerReposSection(repos)}

            <div class="drawer-footer-time" onclick="togglePatchDrawer('${pkg}')" style="cursor: pointer; display: flex; align-items: center; justify-content: space-between;" title="Click to collapse drawer">
              <div style="display: flex; align-items: center; gap: 4px;">
                <span class="material-symbols-rounded" style="font-size: 13px;">schedule</span>
                <span>Attempted: ${lastRes.timestamp_formatted || 'Recent run'}</span>
              </div>
              <span style="color: var(--primary-cyan); font-weight: 500; font-size: 0.6875rem;">Collapse ▴</span>
            </div>
          </div>
        `;
      } else {
        // Normal patch result from result.json
        let statusBadge = '';
        if (lastRes.status === 'success') {
          statusBadge = `<span class="badge badge-success" style="font-size: 0.75rem;"><span class="material-symbols-rounded" style="font-size: 13px;">check_circle</span> Built</span>`;
        } else if (lastRes.status === 'partial') {
          statusBadge = `<span class="badge badge-warning" style="font-size: 0.75rem;"><span class="material-symbols-rounded" style="font-size: 13px;">warning</span> Partial</span>`;
        } else {
          statusBadge = `<span class="badge badge-danger" style="font-size: 0.75rem;"><span class="material-symbols-rounded" style="font-size: 13px;">error</span> Failed</span>`;
        }

        statusRowHtml = `
          <div class="app-status-row" onclick="togglePatchDrawer('${pkg}')" title="Click to view patch breakdown">
            <div class="app-status-badges">
              <span class="badge-version" title="Built target version">v${escapeHtml(lastRes.version || 'latest')}</span>
              ${statusBadge}
              ${attemptBadgeHtml}
            </div>
            <button class="patch-count-btn" id="drawer-btn-${pkg}" onclick="event.stopPropagation(); togglePatchDrawer('${pkg}')">
              <span class="count-applied">✓ ${lastRes.applied_count || 0}</span>
              ${lastRes.failed_count > 0 ? `<span class="count-failed">✗ ${lastRes.failed_count}</span>` : ''}
              <span class="material-symbols-rounded chevron">expand_more</span>
            </button>
          </div>
        `;

        let runsBodyHtml = '';
        if (hasMultiAttempts) {
          const stratWon = lastRes.winning_strategy || (attemptsList.find(a => a.status === 'success')?.strategy) || null;
          const stratSub = stratWon ? ` • Strategy ${stratWon} Succeeded` : '';
          runsBodyHtml = `
            <div class="drawer-section-title">Patch Attempts (${attemptsList.length} Attempts${stratSub})</div>
            <div class="drawer-attempts-container">
              ${attemptsList.map((att, idx) => renderAttemptCard(att, idx, attemptsList.length, lastRes.patch_owners)).join('')}
            </div>
          `;
        } else {
          // Applied Patches (with owner badge and compact options)
          const appliedList = (lastRes.applied_patches || []).map(p => {
            const pName = resolvePatchDisplayName(p, '');
            const pOwner = resolvePatchOwner(p, lastRes.patch_owners);
            const ownerChip = formatPatchOwnerChip(pOwner);
            const optsHtml = typeof p === 'object' && p.options ? formatPatchOptions(p.options) : '';
            return `
              <div class="drawer-patch-item">
                <div class="drawer-patch-head">
                  <span class="material-symbols-rounded" style="font-size: 14px; color: var(--color-success); flex-shrink: 0;">check</span>
                  <span>${escapeHtml(pName)}</span>
                  ${ownerChip}
                  ${optsHtml}
                </div>
              </div>
            `;
          }).join('');

          // Failed Patches (with owner badge, clean 1-line summary + collapsible stack trace)
          const failedList = (lastRes.failed_patches || []).map(p => {
            const pReason = typeof p === 'object' ? (p.reason || p.error || '') : '';
            const pName = resolvePatchDisplayName(p, pReason);
            const pOwner = resolvePatchOwner(p, lastRes.patch_owners);
            const ownerChip = formatPatchOwnerChip(pOwner);
            const err = cleanPatchErrorMessage(pReason);
            const stackHtml = err.stack
              ? `<details class="stacktrace-details"><summary>View stack trace ▾</summary><pre class="stacktrace-pre">${escapeHtml(err.stack)}</pre></details>`
              : '';

            return `
              <div class="drawer-patch-item failed">
                <div class="drawer-patch-head">
                  <span class="material-symbols-rounded" style="font-size: 14px; color: var(--color-danger); flex-shrink: 0;">close</span>
                  <span>${escapeHtml(pName)} ${ownerChip} — <span style="font-weight: 500;">${escapeHtml(err.summary)}</span></span>
                </div>
                ${stackHtml}
              </div>
            `;
          }).join('');

          runsBodyHtml = `
            ${appliedList ? `<div class="drawer-section-title">Applied Patches (${lastRes.applied_count})</div><div class="drawer-patch-list">${appliedList}</div>` : ''}
            ${failedList ? `<div class="drawer-section-title" style="color: var(--color-danger);">Failed Patches (${lastRes.failed_count})</div><div class="drawer-patch-list">${failedList}</div>` : ''}
            ${!appliedList && !failedList ? `<div style="color: var(--text-dim); margin-bottom: 8px;">No patch breakdown recorded in result.json.</div>` : ''}
          `;
        }

        drawerHtml = `
          <div class="patch-drawer" id="drawer-${pkg}">
            ${runsBodyHtml}

            ${renderDrawerReposSection(repos)}

            <div class="drawer-footer-time" onclick="togglePatchDrawer('${pkg}')" style="cursor: pointer; display: flex; align-items: center; justify-content: space-between;" title="Click to collapse drawer">
              <div style="display: flex; align-items: center; gap: 4px;">
                <span class="material-symbols-rounded" style="font-size: 13px;">schedule</span>
                <span>Last built: ${lastRes.timestamp_formatted || 'N/A'}</span>
              </div>
              <span style="color: var(--primary-cyan); font-weight: 500; font-size: 0.6875rem;">Collapse ▴</span>
            </div>
          </div>
        `;
      }
    } else {
      statusRowHtml = `
        <div class="app-status-row" style="color: var(--text-dim);" onclick="togglePatchDrawer('${pkg}')">
          <div class="app-status-badges">
            <span class="meta-chip" style="font-size: 0.75rem;"><span class="material-symbols-rounded" style="font-size: 13px;">hourglass_empty</span> Never Run</span>
          </div>
          <button class="patch-count-btn" id="drawer-btn-${pkg}" onclick="event.stopPropagation(); togglePatchDrawer('${pkg}')">
            <span>Repositories ▾</span>
          </button>
        </div>
      `;

      drawerHtml = `
        <div class="patch-drawer" id="drawer-${pkg}">
          ${renderDrawerReposSection(repos)}
          <div class="drawer-footer-time" onclick="togglePatchDrawer('${pkg}')" style="cursor: pointer; display: flex; align-items: center; justify-content: space-between;" title="Click to collapse drawer">
            <div style="display: flex; align-items: center; gap: 4px;">
              <span class="material-symbols-rounded" style="font-size: 13px;">info</span>
              <span>Waiting for initial patching execution.</span>
            </div>
            <span style="color: var(--primary-cyan); font-weight: 500; font-size: 0.6875rem;">Collapse ▴</span>
          </div>
        </div>
      `;
    }

    return `
      <div class="app-card ${isEnabled ? '' : 'is-disabled'}">
        <div class="app-card-header">
          <div class="app-avatar">
            ${avatarHtml}
          </div>
          <div class="app-titles">
            <div class="app-name">${escapeHtml(friendlyName)}</div>
            <div class="app-package" title="${pkg}">${pkg}</div>
          </div>
          <label class="toggle-switch" title="${isEnabled ? 'Active for next run (Click to disable)' : 'Disabled for next run (Click to enable)'}">
            <input type="checkbox" ${isEnabled ? 'checked' : ''} onchange="toggleAppActive('${pkg}', this.checked)">
            <span class="toggle-slider"></span>
          </label>
        </div>

        ${statusRowHtml}
        ${drawerHtml}

        <div class="app-meta-tags">
          ${repoSummaryChip}
          ${aliasChip}
          ${archChip}
        </div>

        <div class="app-card-footer">
          <div class="patch-split-group">
            <button onclick="runSingleAppPatch('${pkg}')" class="btn btn-sm btn-patch-now" title="Patch only ${pkg} right now">
              <span class="material-symbols-rounded" style="font-size: 15px;">play_arrow</span>
              <span>Patch Now</span>
            </button>
            <button type="button" onclick="openCustomPatchModal('${pkg}')" class="btn btn-sm btn-patch-now btn-patch-options" title="Choose target version or local-only mode for ${pkg}" aria-label="Patch options for ${pkg}">
              <span class="material-symbols-rounded" style="font-size: 16px;">expand_more</span>
            </button>
          </div>
          <div class="card-actions-group">
            ${lastRes?.download_url ? `
              <a href="${escapeHtml(lastRes.download_url)}" download="${escapeHtml(lastRes.apk_name || (pkg + '.apk'))}" class="btn btn-primary btn-sm" title="Direct download patched APK (v${escapeHtml(lastRes.version || '')})" onclick="event.stopPropagation()">
                <span class="material-symbols-rounded" style="font-size: 16px;">download</span>
              </a>
              <button type="button" class="btn btn-secondary btn-sm" data-package="${escapeHtml(pkg)}" onclick="openObtainiumModal(this.dataset.package)" title="Obtainium QR code" aria-label="Obtainium QR code for ${escapeHtml(pkg)}">
                <span class="material-symbols-rounded" style="font-size: 16px;" aria-hidden="true">qr_code</span>
              </button>
            ` : ''}
            <button onclick="openEditAppModal('${pkg}')" class="btn btn-secondary btn-sm" title="Configure App & Patches">
              <span class="material-symbols-rounded" style="font-size: 16px;">tune</span>
            </button>
            <div class="card-more-wrap">
              <button type="button" id="more-btn-${pkg}" onclick="toggleCardMoreMenu('${pkg}', event)" class="btn btn-secondary btn-sm btn-icon-only" title="More actions for ${pkg}" aria-haspopup="true" aria-expanded="false">
                <span class="material-symbols-rounded" style="font-size: 16px;">more_vert</span>
              </button>
              <div id="more-menu-${pkg}" class="card-more-menu" role="menu" onclick="event.stopPropagation()">
                <button type="button" class="card-more-item" role="menuitem" onclick="closeAllCardMoreMenus(); openUploadPackageModal('${pkg}')">
                  <span class="material-symbols-rounded">upload</span>
                  <span>Upload Base Package</span>
                </button>
                <button type="button" class="card-more-item" role="menuitem" onclick="closeAllCardMoreMenus(); navigateToPackageFiles('${pkg}')">
                  <span class="material-symbols-rounded">folder_open</span>
                  <span>Browse Files</span>
                </button>
                <div class="card-more-divider"></div>
                <button type="button" class="card-more-item danger" role="menuitem" onclick="closeAllCardMoreMenus(); deleteConfigApp('${pkg}')">
                  <span class="material-symbols-rounded">delete</span>
                  <span>Remove App</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }).join('');

  // Restore open state for drawers that were open prior to re-render
  openDrawers.forEach(pkg => {
    const drawer = document.getElementById('drawer-' + pkg);
    const btn = document.getElementById('drawer-btn-' + pkg);
    if (drawer) drawer.classList.add('open');
    if (btn) btn.classList.add('open');
  });
}

async function toggleAppActive(pkg, isChecked) {
  try {
    const res = await fetch('/api/config/app/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ package: pkg, enabled: isChecked })
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || 'Toggle failed');
    }
    showToast(`${pkg} ${isChecked ? 'enabled' : 'disabled'} for next run`, 'success');
    await loadConfig();
  } catch (err) {
    showToast(`Failed to toggle ${pkg}: ${err.message}`, 'error');
    await loadConfig();
  }
}

async function runSingleAppPatch(pkg, targetVersion = null, localOnly = null) {
  try {
    const cleanVer = targetVersion ? String(targetVersion).trim() : '';
    const params = new URLSearchParams();
    if (cleanVer) params.set('target_version', cleanVer);
    if (localOnly === true || localOnly === false) params.set('local_only', String(localOnly));
    const qs = params.toString() ? `?${params.toString()}` : '';
    const res = await fetch(`/api/run/${encodeURIComponent(pkg)}${qs}`, { method: 'POST' });
    if (res.status === 409) {
      showToast('A pipeline run is already in progress! Enabled app for future runs.', 'warning');
      openTerminalAndConnect();
      await loadConfig();
      return;
    }
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.detail || `Run trigger returned ${res.status}`);
    }

    const data = await res.json().catch(() => ({}));
    const appName = getAppDisplayName(pkg);
    const flags = [cleanVer ? `v${cleanVer}` : '', localOnly === true ? 'local-only' : ''].filter(Boolean);
    const verLabel = flags.length ? ` (${flags.join(', ')})` : '';
    if (data && data.uncommented) {
      showToast(`Enabled ${appName || pkg} in config & initiated patching pipeline${verLabel}!`, 'success');
    } else {
      showToast(`Patching pipeline initiated for ${appName || pkg}${verLabel}!`, 'success');
    }
    state.status = {
      ...state.status,
      is_running: true,
      active_run: { source: 'manual', package: pkg },
      active_lock: { source: 'manual', package: pkg },
    };
    renderStatus(state.status);
    openTerminalAndConnect();
    loadStatus();
    await loadConfig();
  } catch (e) {
    showToast(`Failed to trigger patch for ${pkg}: ${e.message}`, 'error');
  }
}

function togglePatchDrawer(pkg) {
  if (!pkg) return;
  const drawer = document.getElementById('drawer-' + pkg);
  const btn = document.getElementById('drawer-btn-' + pkg);
  if (!drawer) return;
  const isCurrentlyOpen = drawer.classList.contains('open');
  if (isCurrentlyOpen) {
    drawer.classList.remove('open');
    if (btn) btn.classList.remove('open');
  } else {
    drawer.classList.add('open');
    if (btn) btn.classList.add('open');
  }
}

function cleanRepoSlug(url) {
  if (!url) return '';
  return String(url)
    .trim()
    .replace(/^https?:\/\/(www\.)?github\.com\//, '')
    .replace(/^https?:\/\/(www\.)?gitlab\.com\//, '')
    .replace(/^git@github\.com:/, '')
    .replace(/^git@gitlab\.com:/, '')
    .replace(/\.git$/, '')
    .replace(/\/+$/, '');
}

function formatRepoUrl(arg1, arg2) {
  let source = 'github';
  let repo = '';

  if (arg2 !== undefined) {
    const a1 = String(arg1).toLowerCase().trim();
    const a2 = String(arg2).toLowerCase().trim();
    if (a1 === 'github' || a1 === 'gitlab') {
      source = a1;
      repo = arg2;
    } else if (a2 === 'github' || a2 === 'gitlab') {
      source = a2;
      repo = arg1;
    } else {
      source = a1 || 'github';
      repo = arg2;
    }
  } else {
    repo = arg1;
  }

  if (!repo) return '';
  const trimmed = String(repo).trim();

  // If already a full URL
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed.replace(/\.git$/, '').replace(/\/+$/, '');
  }

  const slug = cleanRepoSlug(trimmed);
  if (source === 'gitlab' || trimmed.includes('gitlab.com')) {
    return `https://gitlab.com/${slug}`;
  }
  return `https://github.com/${slug}`;
}

function extractRepoOwner(repoUrl) {
  if (!repoUrl) return 'default';
  const clean = repoUrl.trim().replace(/\/+$/, '');
  if (clean.includes('github.com/')) {
    const parts = clean.split('github.com/')[1].split('/');
    return parts[0] || 'default';
  }
  if (clean.includes('gitlab.com/')) {
    const parts = clean.split('gitlab.com/')[1].split('/');
    return parts[0] || 'default';
  }
  const parts = clean.split('/').filter(Boolean);
  if (parts.length >= 2) return parts[parts.length - 2];
  return parts[0] || 'default';
}

// ---------------------------------------------------------------------------
// Global Patch Repositories View & Version Tracking
// ---------------------------------------------------------------------------
function updateRepoUpdateControls(data) {
  const badgeEl = document.getElementById('repos-update-badge');
  const updatesCount = data?.summary?.updates_available || 0;
  if (badgeEl) {
    if (updatesCount > 0) {
      badgeEl.textContent = String(updatesCount);
      badgeEl.title = `${updatesCount} patch repositor${updatesCount === 1 ? 'y has' : 'ies have'} an update available`;
      badgeEl.classList.remove('hidden');
    } else {
      badgeEl.classList.add('hidden');
    }
  }

  let updatableChannels = data?.summary?.updatable_channels;
  if (typeof updatableChannels !== 'number') {
    updatableChannels = 0;
    Object.values(data?.repos || {}).forEach(repoInfo => {
      Object.values(repoInfo?.channels || {}).forEach(ch => {
        if (ch?.update_available === true) updatableChannels += 1;
      });
    });
  }

  const updateAllBtn = document.getElementById('btn-update-all-repos');
  const updateAllLabel = document.getElementById('label-update-all-repos');
  const updateAllIcon = document.getElementById('icon-update-all-repos');
  if (updateAllBtn) {
    if (state.updatingAllRepos) {
      updateAllBtn.classList.remove('hidden');
      updateAllBtn.disabled = true;
      if (updateAllIcon) {
        updateAllIcon.textContent = 'sync';
        updateAllIcon.style.animation = 'spin 0.8s linear infinite';
      }
      if (updateAllLabel) updateAllLabel.textContent = 'Updating All...';
    } else if (updatableChannels > 0) {
      updateAllBtn.classList.remove('hidden');
      updateAllBtn.disabled = false;
      if (updateAllIcon) {
        updateAllIcon.textContent = 'download';
        updateAllIcon.style.animation = '';
      }
      if (updateAllLabel) updateAllLabel.textContent = `Update All Repos (${updatableChannels})`;
    } else {
      updateAllBtn.classList.add('hidden');
      updateAllBtn.disabled = false;
      if (updateAllIcon) {
        updateAllIcon.textContent = 'download';
        updateAllIcon.style.animation = '';
      }
    }
  }
}

async function checkRepoVersions(force = false) {
  const checkBtn = document.getElementById('btn-check-repo-updates');
  const checkIcon = document.getElementById('icon-check-repo-updates');
  const lastCheckedEl = document.getElementById('repos-last-checked');

  state.repoVersionsLoading = true;
  if (force && checkBtn) {
    checkBtn.disabled = true;
    if (checkIcon) checkIcon.style.animation = 'spin 0.8s linear infinite';
  }
  if (!state.repoVersions && state.activeTab === 'repos') {
    renderGlobalRepos();
  }

  try {
    const res = await fetch(`/api/repos/versions?force=${force}&_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`Server returned HTTP ${res.status}`);
    const data = await res.json();
    state.repoVersions = data;

    const updatesCount = data?.summary?.updates_available || 0;
    updateRepoUpdateControls(data);

    if (lastCheckedEl) {
      const checkedStr = data.checked_at ? new Date(data.checked_at).toLocaleTimeString() : 'Just now';
      if (data.cooldown) {
        lastCheckedEl.textContent = `Checked at ${checkedStr} • Cooldown active (${data.cooldown_remaining || 60}s)`;
      } else if (data.cached) {
        lastCheckedEl.textContent = `Last checked: ${checkedStr} (cached)`;
      } else {
        lastCheckedEl.textContent = `Last checked: ${checkedStr}`;
      }
    }

    renderGlobalRepos();

    if (force) {
      if (data.cooldown) {
        showToast(`Checked recently. Please wait ${data.cooldown_remaining || 60}s before checking again.`, 'warning');
      } else if (data.summary?.errors > 0 && data.summary?.total_repos === data.summary?.errors) {
        showToast('Could not reach GitHub/GitLab for patch repo updates.', 'error');
      } else if (updatesCount > 0) {
        showToast(`${updatesCount} patch repositor${updatesCount === 1 ? 'y has' : 'ies have'} an update available.`, 'info');
      } else {
        showToast('All patch repositories are up to date.', 'success');
      }
    }

    return data;
  } catch (err) {
    console.warn('Failed to check patch repo versions:', err);
    if (lastCheckedEl) {
      lastCheckedEl.textContent = `Upstream check failed: ${err.message || 'Network error'}`;
    }
    if (force) {
      showToast(`Failed to check repo versions: ${err.message || 'Network error'}`, 'error');
    }
  } finally {
    state.repoVersionsLoading = false;
    if (force && checkBtn) {
      setTimeout(() => {
        checkBtn.disabled = false;
        if (checkIcon) checkIcon.style.animation = '';
      }, 500);
    } else if (state.activeTab === 'repos') {
      renderGlobalRepos();
    }
  }
}

async function downloadSingleRepoUpdate(repoUrl, channel) {
  if (!repoUrl || !channel) return;
  const key = `${repoUrl}::${channel}`;
  if (state.downloadingRepoKeys.has(key) || state.updatingAllRepos) return;

  state.downloadingRepoKeys.add(key);
  renderGlobalRepos();

  try {
    const res = await fetch('/api/repos/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repo_url: repoUrl, channel })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Download failed (HTTP ${res.status})`);
    }
    if (data.versions) {
      state.repoVersions = data.versions;
      updateRepoUpdateControls(data.versions);
    }
    const slug = cleanRepoSlug(repoUrl);
    showToast(`Updated ${slug} (${channel}) to v${data.version}`, 'success');
  } catch (err) {
    showToast(err.message || 'Failed to download repository update', 'error');
  } finally {
    state.downloadingRepoKeys.delete(key);
    renderGlobalRepos();
  }
}

async function downloadAllRepoUpdates() {
  if (state.updatingAllRepos) return;
  state.updatingAllRepos = true;
  updateRepoUpdateControls(state.repoVersions);
  renderGlobalRepos();

  try {
    const res = await fetch('/api/repos/download-all', { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Batch update failed (HTTP ${res.status})`);
    }
    if (data.versions) {
      state.repoVersions = data.versions;
    }
    const updatedCount = Array.isArray(data.updated) ? data.updated.length : 0;
    const failedCount = Array.isArray(data.failed) ? data.failed.length : 0;
    if (failedCount > 0 && updatedCount > 0) {
      showToast(`Updated ${updatedCount} repo bundle(s); ${failedCount} failed.`, 'warning');
    } else if (failedCount > 0) {
      showToast(`Failed to update ${failedCount} repo bundle(s).`, 'error');
    } else if (updatedCount > 0) {
      showToast(`Successfully updated ${updatedCount} patch repo bundle(s).`, 'success');
    } else {
      showToast('All cached patch repositories are already up to date.', 'info');
    }
  } catch (err) {
    showToast(err.message || 'Failed to update repositories', 'error');
  } finally {
    state.updatingAllRepos = false;
    updateRepoUpdateControls(state.repoVersions);
    renderGlobalRepos();
  }
}

function findRepoVersionInfo(repoUrl) {
  const reposMap = state.repoVersions?.repos;
  if (!reposMap || typeof reposMap !== 'object') return null;

  if (reposMap[repoUrl]) return reposMap[repoUrl];
  const targetSlug = cleanRepoSlug(repoUrl).toLowerCase();

  for (const entry of Object.values(reposMap)) {
    if (Array.isArray(entry.raw_urls) && entry.raw_urls.includes(repoUrl)) {
      return entry;
    }
    if (entry.slug && entry.slug.toLowerCase() === targetSlug) {
      return entry;
    }
  }
  return null;
}

function formatRepoUpstreamDisplay(chData) {
  if (!chData) return '';
  if (chData.upstream_tag) return chData.upstream_tag;
  if (chData.upstream_version) return `v${chData.upstream_version}`;
  return '';
}

function renderRepoChannelRow(repoUrl, channelKey, label, chData, isActive, activeApps, hostLabel, repoError) {
  const isLoading = !state.repoVersions && state.repoVersionsLoading;
  const isDownloading = state.downloadingRepoKeys.has(`${repoUrl}::${channelKey}`) || (state.updatingAllRepos && chData?.status === 'update_available');
  const diskVer = chData?.disk_version || null;
  const diskText = diskVer ? `v${diskVer}` : 'Not cached';
  const diskClass = diskVer ? 'repo-version-pill' : 'repo-version-pill is-muted';
  const diskTitle = chData?.disk_filename
    ? `Cached file: ${chData.disk_filename}`
    : `No ${channelKey} bundle cached on disk yet`;

  const upDisplay = formatRepoUpstreamDisplay(chData);
  const relUrl = chData?.release_url;
  const isSafeRelUrl = typeof relUrl === 'string' && (relUrl.startsWith('https://github.com/') || relUrl.startsWith('https://gitlab.com/'));

  let upstreamHtml = '';
  if (isLoading && !chData) {
    upstreamHtml = `<span class="repo-version-pill is-muted">Checking...</span>`;
  } else if (upDisplay) {
    const sameNote = channelKey === 'pre-release' && chData?.is_prerelease === false ? ' (latest release)' : '';
    const pubDate = chData?.published_at ? ` • Published ${new Date(chData.published_at).toLocaleDateString()}` : '';
    const upTitle = `${hostLabel} release: ${upDisplay}${sameNote}${pubDate}`;
    if (isSafeRelUrl) {
      upstreamHtml = `<a href="${escapeHtml(relUrl)}" target="_blank" rel="noopener noreferrer" class="repo-version-pill" title="${escapeHtml(upTitle)}" onclick="event.stopPropagation()"><span>${escapeHtml(upDisplay)}</span><span class="material-symbols-rounded" style="font-size: 11px; opacity: 0.75;">open_in_new</span></a>`;
    } else {
      upstreamHtml = `<span class="repo-version-pill" title="${escapeHtml(upTitle)}">${escapeHtml(upDisplay)}</span>`;
    }
  } else if (repoError) {
    upstreamHtml = `<span class="repo-version-pill is-muted" title="${escapeHtml(repoError)}">Unavailable</span>`;
  } else {
    upstreamHtml = `<span class="repo-version-pill is-muted">None</span>`;
  }

  let statusHtml = '';
  const status = chData?.status;
  if (status === 'update_available') {
    if (isDownloading) {
      statusHtml = `<button type="button" class="badge badge-warning repo-status-pill btn-repo-update" disabled title="Downloading ${escapeHtml(channelKey)} update..."><span class="material-symbols-rounded" style="font-size: 12px; animation: spin 0.8s linear infinite;">sync</span> Updating...</button>`;
    } else {
      statusHtml = `<button type="button" class="badge badge-warning repo-status-pill btn-repo-update" data-repo-url="${escapeHtml(repoUrl)}" data-repo-channel="${escapeHtml(channelKey)}" onclick="downloadSingleRepoUpdate(this.dataset.repoUrl, this.dataset.repoChannel)" title="Download latest ${escapeHtml(channelKey)} bundle from ${escapeHtml(hostLabel)}"><span class="material-symbols-rounded" style="font-size: 12px;">arrow_upward</span> Update</button>`;
    }
  } else if (status === 'up_to_date') {
    statusHtml = `<span class="badge badge-success repo-status-pill" title="On-disk bundle matches latest ${escapeHtml(hostLabel)} release"><span class="material-symbols-rounded" style="font-size: 12px;">check</span> Up to date</span>`;
  } else if (status === 'not_cached') {
    statusHtml = `<span class="badge badge-neutral repo-status-pill" title="Not downloaded to local patch cache yet">Not cached</span>`;
  } else if (status === 'error') {
    statusHtml = `<span class="badge badge-danger repo-status-pill" title="${escapeHtml(repoError || 'Check failed')}">Error</span>`;
  }

  const appsTitle = activeApps.length > 0 ? `Used by: ${activeApps.join(', ')}` : '';
  const inUseBadge = isActive
    ? `<span class="repo-channel-inuse" title="${escapeHtml(appsTitle)}">In use${activeApps.length > 1 ? ` (${activeApps.length})` : ''}</span>`
    : '';

  return `
    <div class="repo-channel-row ${isActive ? 'is-active-channel' : ''}">
      <div class="repo-channel-label-group">
        <span class="repo-channel-name">${escapeHtml(label)}</span>
        ${inUseBadge}
      </div>
      <div class="repo-versions-compare">
        <span class="repo-ver-pair">
          <span class="repo-ver-label">Disk:</span>
          <span class="${diskClass}" title="${escapeHtml(diskTitle)}">${escapeHtml(diskText)}</span>
        </span>
        <span class="repo-ver-pair">
          <span class="repo-ver-label">${escapeHtml(hostLabel)}:</span>
          ${upstreamHtml}
        </span>
        ${statusHtml}
      </div>
    </div>
  `;
}

function renderGlobalRepos() {
  const container = document.getElementById('repos-container');
  if (!container) return;

  const repos = state.globalRepos;
  if (repos.length === 0) {
    container.innerHTML = `<p style="color: var(--text-muted); padding: 20px;">No global patch repositories configured.</p>`;
    return;
  }

  container.innerHTML = repos.map(repo => {
    const slug = cleanRepoSlug(repo);
    const isGitLab = repo.includes('gitlab.com');
    const hostLabel = isGitLab ? 'GitLab' : 'GitHub';
    const repoUrl = formatRepoUrl(isGitLab ? 'gitlab' : 'github', repo);
    const versionInfo = findRepoVersionInfo(repo);
    const activeChannels = versionInfo?.active_channels || [];
    const appsByChannel = versionInfo?.apps_by_channel || {};
    const channelsMap = versionInfo?.channels || {};
    const repoErr = versionInfo?.error || null;
    const downloadRepoUrl = versionInfo?.url || repo;

    const latestRow = renderRepoChannelRow(
      downloadRepoUrl,
      'latest',
      'Stable',
      channelsMap['latest'],
      activeChannels.includes('latest'),
      appsByChannel['latest'] || [],
      hostLabel,
      repoErr
    );
    const preRow = renderRepoChannelRow(
      downloadRepoUrl,
      'pre-release',
      'Pre-release',
      channelsMap['pre-release'],
      activeChannels.includes('pre-release'),
      appsByChannel['pre-release'] || [],
      hostLabel,
      repoErr
    );

    const errorBanner = repoErr
      ? `<div class="repo-card-error"><span class="material-symbols-rounded" style="font-size: 14px; flex-shrink: 0; margin-top: 1px;">warning</span><span>${escapeHtml(repoErr)}</span></div>`
      : '';

    return `
      <div class="stat-card repo-card">
        <div class="repo-card-header">
          <div class="stat-icon-wrap" style="width: 38px; height: 38px;">
            <span class="material-symbols-rounded">${isGitLab ? 'code' : 'hub'}</span>
          </div>
          <div class="stat-info" style="min-width: 0;">
            <a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener noreferrer" class="repo-card-title-link" title="${escapeHtml(repoUrl)}" onclick="event.stopPropagation()">
              <span>${escapeHtml(slug)}</span>
              <span class="material-symbols-rounded" style="font-size: 14px; opacity: 0.7;">open_in_new</span>
            </a>
            <a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener noreferrer" class="repo-card-url-link" title="${escapeHtml(repoUrl)}" onclick="event.stopPropagation()">${escapeHtml(repo)}</a>
          </div>
          <button onclick="deleteGlobalRepo('${escapeHtml(repo)}')" class="btn btn-danger btn-sm btn-icon-only" title="Delete repository">
            <span class="material-symbols-rounded" style="font-size: 16px;">delete</span>
          </button>
        </div>
        <div class="repo-channels-list">
          ${latestRow}
          ${preRow}
        </div>
        ${errorBanner}
      </div>
    `;
  }).join('');
}

async function promptAddGlobalRepo() {
  const url = prompt('Enter the full GitHub or GitLab repository URL:');
  if (!url || !url.trim()) return;

  try {
    const res = await fetch('/api/config/repos', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repo_url: url.trim() })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Failed to add repo');
    }
    showToast('Repository added to config.yaml', 'success');
    await loadConfig();
    checkRepoVersions(false);
  } catch (e) {
    showToast(e.message, 'error');
  }
}

async function deleteGlobalRepo(repoUrl) {
  const normalizeUrl = (u) => String(u || '').trim().replace(/\/+$/, '');
  const target = normalizeUrl(repoUrl);
  const affectedApps = (state.configuredApps || []).filter(pkg =>
    (pkg.repos || []).some(r => normalizeUrl(r) === target)
  );

  let confirmMsg = `Are you sure you want to remove repository:\n${repoUrl}?`;
  if (affectedApps.length > 0) {
    const appLines = affectedApps.map(pkg => {
      const name = pkg.package_name || pkg.package;
      return pkg.enabled === false ? `• ${name} (disabled)` : `• ${name}`;
    });
    confirmMsg += `\n\nThis will also remove it from ${affectedApps.length} configured app(s):\n${appLines.join('\n')}`;
  }

  if (!confirm(confirmMsg)) return;

  try {
    const res = await fetch('/api/config/repos', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repo_url: repoUrl })
    });
    if (!res.ok) {
      let detail = 'Failed to delete repo';
      try {
        const err = await res.json();
        if (err && err.detail) detail = err.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    showToast('Repository removed', 'success');
    await loadConfig();
    checkRepoVersions(false);
  } catch (e) {
    showToast(e.message, 'error');
  }
}

// ---------------------------------------------------------------------------
// Settings Tab & Configuration Management
// ---------------------------------------------------------------------------

async function loadSettings(showFeedback = false) {
  const btnReload = document.getElementById('btn-reload-settings');
  if (showFeedback && btnReload) {
    btnReload.disabled = true;
    btnReload.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite;">sync</span> <span>Reloading...</span>';
  }

  try {
    const res = await fetch(`/api/settings?_t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error('Failed to fetch settings');
    const data = await res.json();
    state.settings = data;
    renderSettings(data);
    if (showFeedback) {
      showToast('Settings reloaded from disk', 'success');
    }
  } catch (err) {
    console.error('Error loading settings:', err);
    if (showFeedback) {
      showToast('Error loading settings: ' + err.message, 'error');
    }
  } finally {
    if (showFeedback && btnReload) {
      btnReload.disabled = false;
      btnReload.innerHTML = '<span class="material-symbols-rounded">refresh</span> <span>Reload</span>';
    }
  }
}

async function handleUpdateMorpheCli() {
  const btn = document.getElementById('btn-update-cli');
  const inpCli = document.getElementById('setting-cli-version');
  const origText = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite; font-size: 16px;">sync</span> <span>Checking...</span>';
  }
  if (inpCli) {
    inpCli.value = 'Checking GitHub...';
  }
  try {
    const res = await fetch('/api/settings/cli/update', { method: 'POST' });
    const data = await res.json();
    if (data.status === 'updated' || data.updated) {
      showToast(`Morphe CLI successfully updated to ${data.tag || data.version}!`, 'success');
    } else if (data.status === 'up_to_date') {
      showToast(`Morphe CLI is already up to date (${data.version || 'latest'})`, 'info');
    } else if (data.error) {
      showToast(`Morphe CLI update check: ${data.error}`, 'warning');
    } else {
      showToast(data.message || 'Check complete', 'info');
    }
    await loadSettings();
  } catch (err) {
    console.error('Error updating Morphe CLI:', err);
    showToast('Failed to check Morphe CLI update: ' + err.message, 'error');
    if (inpCli && state.settings?.system?.cli_version) {
      inpCli.value = state.settings.system.cli_version;
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origText || '<span class="material-symbols-rounded" style="font-size: 16px;">sync</span> <span>Check Update</span>';
    }
  }
}

function renderSettings(settings) {
  if (!settings) return;

  const sys = settings.system || settings || {};
  const creds = settings.credentials || {};
  const email = settings.email || {};

  // 1. System & Build Configuration
  const selArch = document.getElementById('setting-arch');
  if (selArch && sys.architecture) {
    selArch.value = sys.architecture;
    state.systemArch = sys.architecture;
  }

  const inpCli = document.getElementById('setting-cli-version');
  const cliBadge = document.getElementById('cli-update-badge');
  const cliSubtext = document.getElementById('setting-cli-subtext');
  if (inpCli) {
    const rawCli = sys.cli_version || sys.morphe_cli_version || 'Not Installed';
    inpCli.value = (rawCli.startsWith('v') || rawCli === 'Not Installed' || rawCli === 'Checking...' || rawCli === 'Loading...')
      ? rawCli
      : `v${rawCli}`;
    if (sys.cli_update_available) {
      if (cliBadge) {
        cliBadge.style.display = 'inline-block';
        cliBadge.textContent = `New: ${sys.cli_latest_version || 'Available'}`;
      }
      if (cliSubtext) {
        cliSubtext.textContent = `Update available (${sys.cli_latest_version}). Checked and updated automatically on schedule.`;
      }
    } else {
      if (cliBadge) cliBadge.style.display = 'none';
      if (cliSubtext) {
        cliSubtext.textContent = 'Morphe Desktop CLI jar. Checked and updated automatically on schedule.';
      }
    }
  }

  const inpTz = document.getElementById('setting-timezone');
  if (inpTz && sys.timezone !== undefined) inpTz.value = sys.timezone || 'UTC';

  const inpSched = document.getElementById('setting-schedule-time');
  if (inpSched && sys.schedule_time !== undefined) inpSched.value = sys.schedule_time || '03:00';

  const chkStrip = document.getElementById('setting-striplibs');
  if (chkStrip && sys.striplibs !== undefined) chkStrip.checked = sys.striplibs !== false;

  const chkLowSpec = document.getElementById('setting-lowspec');
  if (chkLowSpec && sys.low_spec_mode !== undefined) {
    chkLowSpec.checked = sys.low_spec_mode === true || String(sys.low_spec_mode).toLowerCase() === 'true';
  }

  const chkStartup = document.getElementById('setting-run-on-startup');
  if (chkStartup && sys.run_on_startup !== undefined) {
    chkStartup.checked = sys.run_on_startup === true || String(sys.run_on_startup).toLowerCase() === 'true';
  }

  const inpMaxLogs = document.getElementById('setting-max-logs');
  if (inpMaxLogs && sys.max_logs !== undefined && sys.max_logs !== null) {
    inpMaxLogs.value = sys.max_logs;
  }

  // Repository Ingress & Base URL Selector
  const selEndpoint = document.getElementById('setting-endpoint-select');
  const customGroup = document.getElementById('setting-custom-url-group');
  const inpCustomUrl = document.getElementById('setting-custom-url');

  if (selEndpoint) {
    selEndpoint.innerHTML = '';

    // 1. Auto option (default priority: Tunnels -> Delivery -> Custom -> Local)
    const optAuto = document.createElement('option');
    optAuto.value = 'auto';
    const resolvedPreview = sys.active_base_url || sys.base_url || '';
    optAuto.textContent = resolvedPreview
      ? `✨ Auto (Active: ${resolvedPreview})`
      : '✨ Auto (Best Available)';
    selEndpoint.appendChild(optAuto);

    // 2. Add detected endpoints (Cloudflare, Pangolin, Tailscale, Delivery, Local)
    const available = sys.available_endpoints || [];
    available.forEach(ep => {
      if (ep.id === 'custom') return;
      const opt = document.createElement('option');
      opt.value = ep.id;
      opt.textContent = `${ep.icon || '🌐'} ${ep.label} (${ep.base_url})`;
      selEndpoint.appendChild(opt);
    });

    // 3. Custom Outside URL option
    const optCustom = document.createElement('option');
    optCustom.value = 'custom';
    optCustom.textContent = '✏️ Custom Outside URL...';
    selEndpoint.appendChild(optCustom);

    // Set active selection to the saved preferred endpoint (or 'auto')
    const rawPreferred = sys.saved_preferred_endpoint || sys.preferred_endpoint || 'auto';
    const hasOption = Array.from(selEndpoint.options).some(o => o.value === rawPreferred);
    const activeId = hasOption ? rawPreferred : 'auto';
    selEndpoint.value = activeId;

    // Show/hide custom URL input
    if (customGroup) {
      if (activeId === 'custom') {
        customGroup.classList.remove('hidden');
      } else {
        customGroup.classList.add('hidden');
      }
    }
  }

  if (inpCustomUrl) {
    inpCustomUrl.value = sys.custom_base_url || '';
  }

  const chkMaxOrig = document.getElementById('setting-max-original-enable');
  const inpMaxOrig = document.getElementById('setting-max-original-packages');
  const origLimit = (sys.max_original_packages !== undefined && sys.max_original_packages !== null && sys.max_original_packages !== '' && String(sys.max_original_packages).toLowerCase() !== 'none')
    ? parseInt(sys.max_original_packages, 10)
    : null;

  if (chkMaxOrig && inpMaxOrig) {
    if (origLimit && origLimit > 0) {
      chkMaxOrig.checked = true;
      inpMaxOrig.disabled = false;
      inpMaxOrig.value = origLimit;
    } else {
      chkMaxOrig.checked = false;
      inpMaxOrig.disabled = true;
      inpMaxOrig.value = '';
    }
  }

  const chkMaxPatched = document.getElementById('setting-max-patched-enable');
  const inpMaxPatched = document.getElementById('setting-max-patched-packages');
  const patchedLimit = (sys.max_patched_packages !== undefined && sys.max_patched_packages !== null && sys.max_patched_packages !== '' && String(sys.max_patched_packages).toLowerCase() !== 'none')
    ? parseInt(sys.max_patched_packages, 10)
    : null;

  if (chkMaxPatched && inpMaxPatched) {
    if (patchedLimit && patchedLimit > 0) {
      chkMaxPatched.checked = true;
      inpMaxPatched.disabled = false;
      inpMaxPatched.value = patchedLimit;
    } else {
      chkMaxPatched.checked = false;
      inpMaxPatched.disabled = true;
      inpMaxPatched.value = '';
    }
  }

  // 2. Email Dispatcher Card
  const emailBadge = document.getElementById('email-status-badge');
  if (emailBadge) {
    emailBadge.textContent = email.enabled ? 'Enabled' : 'Disabled';
    emailBadge.className = email.enabled ? 'badge badge-success' : 'badge badge-neutral';
  }

  const elServer = document.getElementById('email-card-server');
  if (elServer) {
    const secStr = email.use_ssl ? 'SSL' : (email.use_tls ? 'STARTTLS' : 'Plain');
    elServer.textContent = `${email.smtp_server || 'smtp.gmail.com'}:${email.smtp_port || 587} (${secStr})`;
  }

  const elSender = document.getElementById('email-card-sender');
  if (elSender) {
    elSender.textContent = email.sender_email
      ? `${email.sender_name || 'AutoMorph'} <${email.sender_email}>`
      : 'Not configured';
  }

  const elRecipients = document.getElementById('email-card-recipients');
  if (elRecipients) {
    const count = (email.recipients || []).length;
    elRecipients.textContent = count === 1 ? '1 recipient' : `${count} recipients`;
  }

  const elLayout = document.getElementById('email-card-layout');
  if (elLayout) {
    const lMode = (email.layout_mode || 'auto').toUpperCase();
    elLayout.textContent = `${lMode} (threshold: ${email.compact_threshold || 15})`;
  }
}

async function saveSystemSettings() {
  const btn = document.getElementById('btn-save-system-settings');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite;">sync</span> <span>Saving...</span>';
  }

  try {
    const maxLogsVal = parseInt(document.getElementById('setting-max-logs')?.value, 10);

    const chkMaxOrig = document.getElementById('setting-max-original-enable');
    const inpMaxOrig = document.getElementById('setting-max-original-packages');
    let maxOriginalPackages = null;
    if (chkMaxOrig?.checked) {
      const parsed = parseInt(inpMaxOrig?.value, 10);
      if (!Number.isInteger(parsed) || parsed < 1) {
        showToast('Please enter a valid number (at least 1) for Max Original Packages.', 'error');
        inpMaxOrig?.focus();
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = '<span class="material-symbols-rounded">save</span> <span>Save Settings</span>';
        }
        return;
      }
      maxOriginalPackages = parsed;
    }

    const chkMaxPatched = document.getElementById('setting-max-patched-enable');
    const inpMaxPatched = document.getElementById('setting-max-patched-packages');
    let maxPatchedPackages = null;
    if (chkMaxPatched?.checked) {
      const parsed = parseInt(inpMaxPatched?.value, 10);
      if (!Number.isInteger(parsed) || parsed < 1) {
        showToast('Please enter a valid number (at least 1) for Max Patched Packages.', 'error');
        inpMaxPatched?.focus();
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = '<span class="material-symbols-rounded">save</span> <span>Save Settings</span>';
        }
        return;
      }
      maxPatchedPackages = parsed;
    }

    const payload = {
      architecture: document.getElementById('setting-arch')?.value,
      timezone: document.getElementById('setting-timezone')?.value,
      schedule_time: document.getElementById('setting-schedule-time')?.value,
      striplibs: document.getElementById('setting-striplibs')?.checked,
      low_spec_mode: document.getElementById('setting-lowspec')?.checked,
      run_on_startup: document.getElementById('setting-run-on-startup')?.checked,
      max_logs: Number.isInteger(maxLogsVal) && maxLogsVal > 0 ? maxLogsVal : 5,
      max_original_packages: maxOriginalPackages,
      max_patched_packages: maxPatchedPackages,
      preferred_endpoint: document.getElementById('setting-endpoint-select')?.value || 'auto',
      custom_base_url: document.getElementById('setting-custom-url')?.value.trim() || null,
      base_url: document.getElementById('setting-custom-url')?.value.trim() || null,
    };

    const res = await fetch('/api/settings/system', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Failed to save system settings');
    }

    showToast('System & Build settings saved successfully!', 'success');
    await loadSettings();
    await loadStatus();
  } catch (err) {
    showToast('Error saving system settings: ' + err.message, 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<span class="material-symbols-rounded">save</span> <span>Save System Settings</span>';
    }
  }
}

// ---------------------------------------------------------------------------
// Email Dispatcher Configuration Wizard Modal
// ---------------------------------------------------------------------------

function openEmailWizard() {
  const modal = document.getElementById('modal-email-wizard');
  if (!modal) return;

  const email = state.settings?.email || {};

  // Initialize wizard state
  state.emailWizard.step = 1;
  state.emailWizard.recipients = Array.isArray(email.recipients) ? [...email.recipients] : [];

  // Populate inputs
  const chkEnabled = document.getElementById('email-wiz-enabled');
  if (chkEnabled) chkEnabled.checked = email.enabled !== false;

  const inpSenderName = document.getElementById('email-wiz-sender-name');
  if (inpSenderName) inpSenderName.value = email.sender_name || 'AutoMorph';

  const inpSenderEmail = document.getElementById('email-wiz-sender-email');
  if (inpSenderEmail) inpSenderEmail.value = email.sender_email || '';

  const inpSmtpServer = document.getElementById('email-wiz-smtp-server');
  if (inpSmtpServer) inpSmtpServer.value = email.smtp_server || 'smtp.gmail.com';

  const inpSmtpPort = document.getElementById('email-wiz-smtp-port');
  if (inpSmtpPort) inpSmtpPort.value = email.smtp_port || 587;

  // Security radio
  if (email.use_ssl) {
    const r = document.getElementById('sec-ssl');
    if (r) r.checked = true;
  } else if (email.use_tls) {
    const r = document.getElementById('sec-tls');
    if (r) r.checked = true;
  } else {
    const r = document.getElementById('sec-none');
    if (r) r.checked = true;
  }

  const inpPrefix = document.getElementById('email-wiz-subject-prefix');
  if (inpPrefix) inpPrefix.value = email.subject_prefix || '[AutoMorph]';

  // Layout mode radio
  const layout = (email.layout_mode || 'auto').toLowerCase();
  document.querySelectorAll('input[name="email-wiz-layout"]').forEach(r => {
    r.checked = r.value === layout;
  });

  const inpThreshold = document.getElementById('email-wiz-compact-threshold');
  if (inpThreshold) inpThreshold.value = email.compact_threshold || 15;

  const chkAttachJson = document.getElementById('email-wiz-attach-json');
  if (chkAttachJson) chkAttachJson.checked = !!email.attach_result_json;

  // Clear live test feedback banner
  const feedback = document.getElementById('email-wiz-test-feedback');
  if (feedback) {
    feedback.className = 'hidden';
    feedback.innerHTML = '';
  }

  renderEmailWizRecipients();
  updateEmailSubjectPreview();
  renderEmailWizardStep();

  modal.classList.add('open');
}

function closeEmailWizard() {
  const modal = document.getElementById('modal-email-wizard');
  if (modal) modal.classList.remove('open');
}

function renderEmailWizardStep() {
  const step = state.emailWizard.step;

  // Update step indicators
  for (let i = 1; i <= 5; i++) {
    const ind = document.getElementById(`email-wiz-ind-${i}`);
    const content = document.getElementById(`email-wiz-step-${i}`);
    if (ind) {
      ind.classList.toggle('active', i === step);
      ind.classList.toggle('completed', i < step);
    }
    if (content) {
      content.classList.toggle('hidden', i !== step);
    }
  }

  const btnBack = document.getElementById('btn-email-wiz-back');
  const btnNext = document.getElementById('btn-email-wiz-next');
  const btnSave = document.getElementById('btn-email-wiz-save');

  if (btnBack) btnBack.disabled = step === 1;

  if (step === 5) {
    if (btnNext) btnNext.classList.add('hidden');
    if (btnSave) btnSave.classList.remove('hidden');
    renderEmailWizardReview();
  } else {
    if (btnNext) btnNext.classList.remove('hidden');
    if (btnSave) btnSave.classList.add('hidden');
  }
}

function emailWizNextStep() {
  const step = state.emailWizard.step;

  // Validation
  if (step === 1) {
    const senderEmail = document.getElementById('email-wiz-sender-email')?.value.trim();
    const enabled = document.getElementById('email-wiz-enabled')?.checked;
    if (enabled && (!senderEmail || !senderEmail.includes('@'))) {
      showToast('Please enter a valid sender email address', 'warning');
      return;
    }
  } else if (step === 2) {
    const server = document.getElementById('email-wiz-smtp-server')?.value.trim();
    const port = document.getElementById('email-wiz-smtp-port')?.value.trim();
    if (!server) {
      showToast('SMTP server hostname is required', 'warning');
      return;
    }
    if (!port || isNaN(port)) {
      showToast('Valid SMTP port number is required', 'warning');
      return;
    }
  } else if (step === 3) {
    const enabled = document.getElementById('email-wiz-enabled')?.checked;
    if (enabled && state.emailWizard.recipients.length === 0) {
      // Check if user has text in input box
      const pending = document.getElementById('email-wiz-new-recipient')?.value.trim();
      if (pending && pending.includes('@')) {
        addEmailWizRecipient();
      } else {
        showToast('Please add at least one notification recipient', 'warning');
        return;
      }
    }
  }

  if (state.emailWizard.step < 5) {
    state.emailWizard.step++;
    renderEmailWizardStep();
  }
}

function emailWizPrevStep() {
  if (state.emailWizard.step > 1) {
    state.emailWizard.step--;
    renderEmailWizardStep();
  }
}

function addEmailWizRecipient() {
  const inp = document.getElementById('email-wiz-new-recipient');
  if (!inp) return;
  const val = inp.value.trim();
  if (!val) return;

  if (!val.includes('@') || !val.includes('.')) {
    showToast('Please enter a valid email address', 'warning');
    return;
  }

  if (!state.emailWizard.recipients.includes(val)) {
    state.emailWizard.recipients.push(val);
    renderEmailWizRecipients();
  }
  inp.value = '';
  inp.focus();
}

function removeEmailWizRecipient(idx) {
  state.emailWizard.recipients.splice(idx, 1);
  renderEmailWizRecipients();
}

function renderEmailWizRecipients() {
  const container = document.getElementById('email-wiz-recipients-chips');
  if (!container) return;

  if (state.emailWizard.recipients.length === 0) {
    container.innerHTML = '<span style="font-size: 0.8125rem; color: var(--text-dim); font-style: italic;">No recipients added yet.</span>';
    return;
  }

  container.innerHTML = state.emailWizard.recipients.map((rcpt, idx) => `
    <span class="badge" style="background: rgba(32, 207, 206, 0.12); color: var(--primary-cyan); border: 1px solid rgba(32, 207, 206, 0.3); padding: 4px 10px; font-size: 0.8125rem; display: inline-flex; align-items: center; gap: 6px;">
      <span class="material-symbols-rounded" style="font-size: 14px;">mail</span>
      <span>${escapeHtml(rcpt)}</span>
      <button type="button" onclick="removeEmailWizRecipient(${idx})" style="background: none; border: none; color: inherit; cursor: pointer; display: flex; align-items: center; padding: 0; margin-left: 2px;">
        <span class="material-symbols-rounded" style="font-size: 14px;">close</span>
      </button>
    </span>
  `).join('');
}

function updateEmailSubjectPreview() {
  const prefix = document.getElementById('email-wiz-subject-prefix')?.value || '[Morphe Patcher]';
  const preview = document.getElementById('email-wiz-subject-preview');
  if (preview) {
    preview.textContent = `${prefix} Build Report: 3 Patched (12:00)`;
  }
}

function applyEmailPreset(preset) {
  document.querySelectorAll('.email-preset-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.preset === preset);
    btn.style.borderColor = btn.dataset.preset === preset ? 'var(--primary-cyan)' : 'var(--border-subtle)';
  });

  const inpServer = document.getElementById('email-wiz-smtp-server');
  const inpPort = document.getElementById('email-wiz-smtp-port');
  const secTls = document.getElementById('sec-tls');
  const secSsl = document.getElementById('sec-ssl');

  if (preset === 'gmail') {
    if (inpServer) inpServer.value = 'smtp.gmail.com';
    if (inpPort) inpPort.value = 587;
    if (secTls) secTls.checked = true;
  } else if (preset === 'outlook') {
    if (inpServer) inpServer.value = 'smtp.office365.com';
    if (inpPort) inpPort.value = 587;
    if (secTls) secTls.checked = true;
  } else if (preset === 'yahoo') {
    if (inpServer) inpServer.value = 'smtp.mail.yahoo.com';
    if (inpPort) inpPort.value = 465;
    if (secSsl) secSsl.checked = true;
  } else if (preset === 'custom') {
    if (inpServer && !inpServer.value) inpServer.value = 'mail.example.com';
    if (inpPort && !inpPort.value) inpPort.value = 587;
  }
}

function getEmailWizardConfigPayload() {
  const secValue = document.querySelector('input[name="email-wiz-security"]:checked')?.value || 'tls';
  const layoutValue = document.querySelector('input[name="email-wiz-layout"]:checked')?.value || 'auto';

  return {
    enabled: document.getElementById('email-wiz-enabled')?.checked,
    sender_name: document.getElementById('email-wiz-sender-name')?.value.trim() || 'Morphe Patcher',
    sender_email: document.getElementById('email-wiz-sender-email')?.value.trim(),
    smtp_server: document.getElementById('email-wiz-smtp-server')?.value.trim(),
    smtp_port: parseInt(document.getElementById('email-wiz-smtp-port')?.value || '587', 10),
    use_tls: secValue === 'tls',
    use_ssl: secValue === 'ssl',
    recipients: [...state.emailWizard.recipients],
    subject_prefix: document.getElementById('email-wiz-subject-prefix')?.value.trim() || '[Morphe Patcher]',
    layout_mode: layoutValue,
    compact_threshold: parseInt(document.getElementById('email-wiz-compact-threshold')?.value || '15', 10),
    attach_result_json: document.getElementById('email-wiz-attach-json')?.checked,
  };
}

function renderEmailWizardReview() {
  const cfg = getEmailWizardConfigPayload();

  const elStatus = document.getElementById('email-rev-status');
  if (elStatus) {
    elStatus.textContent = cfg.enabled ? 'Enabled' : 'Disabled';
    elStatus.style.color = cfg.enabled ? 'var(--color-success)' : 'var(--text-dim)';
  }

  const elServer = document.getElementById('email-rev-server');
  if (elServer) {
    const secStr = cfg.use_ssl ? 'Direct SSL' : (cfg.use_tls ? 'STARTTLS' : 'Plain');
    elServer.textContent = `${cfg.smtp_server}:${cfg.smtp_port} (${secStr})`;
  }

  const elSender = document.getElementById('email-rev-sender');
  if (elSender) {
    elSender.textContent = `${cfg.sender_name} <${cfg.sender_email || 'none'}>`;
  }

  const elRecipients = document.getElementById('email-rev-recipients');
  if (elRecipients) {
    elRecipients.textContent = cfg.recipients.length > 0 ? cfg.recipients.join(', ') : 'No recipients';
  }

  const elLayout = document.getElementById('email-rev-layout');
  if (elLayout) {
    const jsonStr = cfg.attach_result_json ? 'Attach JSON On' : 'Attach JSON Off';
    elLayout.textContent = `${cfg.layout_mode.toUpperCase()} • ${jsonStr}`;
  }
}

async function sendTestEmailFromWizard() {
  const btn = document.getElementById('btn-email-wiz-test');
  const feedback = document.getElementById('email-wiz-test-feedback');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite;">sync</span> <span>Sending Test...</span>';
  }

  if (feedback) {
    feedback.className = 'hidden';
    feedback.innerHTML = '';
  }

  try {
    const cfg = getEmailWizardConfigPayload();
    const res = await fetch('/api/settings/email/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email_config: cfg }),
    });

    const result = await res.json();
    if (!res.ok || !result.success) {
      throw new Error(result.error || result.detail || 'Test transmission failed');
    }

    if (feedback) {
      feedback.className = '';
      feedback.style.background = 'rgba(16, 185, 129, 0.1)';
      feedback.style.border = '1px solid rgba(16, 185, 129, 0.3)';
      feedback.style.color = '#34d399';
      feedback.innerHTML = `<span class="material-symbols-rounded" style="vertical-align: middle; margin-right: 6px;">check_circle</span> <strong>Success:</strong> ${escapeHtml(result.message || 'Test email successfully dispatched!')}`;
    }
    showToast('Test email sent successfully!', 'success');
  } catch (err) {
    if (feedback) {
      feedback.className = '';
      feedback.style.background = 'rgba(239, 68, 68, 0.1)';
      feedback.style.border = '1px solid rgba(239, 68, 68, 0.3)';
      feedback.style.color = '#f87171';
      feedback.innerHTML = `<span class="material-symbols-rounded" style="vertical-align: middle; margin-right: 6px;">error</span> <strong>Error:</strong> ${escapeHtml(err.message)}`;
    }
    showToast('Failed to send test email: ' + err.message, 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<span class="material-symbols-rounded">send</span> <span>Send Test Email Now</span>';
    }
  }
}

async function sendQuickTestEmail() {
  const btn = document.getElementById('btn-email-test-quick');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite;">sync</span> <span>Sending...</span>';
  }

  try {
    const res = await fetch('/api/settings/email/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });

    const result = await res.json();
    if (!res.ok || !result.success) {
      throw new Error(result.error || result.detail || 'Test email failed');
    }

    showToast(result.message || 'Test email dispatched successfully!', 'success');
  } catch (err) {
    showToast('Test email error: ' + err.message, 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<span class="material-symbols-rounded">send</span> <span>Send Test Email</span>';
    }
  }
}

async function saveEmailWizard() {
  const btn = document.getElementById('btn-email-wiz-save');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded" style="animation: spin 0.8s linear infinite;">sync</span> <span>Saving...</span>';
  }

  try {
    const payload = getEmailWizardConfigPayload();
    const res = await fetch('/api/settings/email', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Failed to save email settings');
    }

    showToast('Email dispatcher settings saved successfully!', 'success');
    closeEmailWizard();
    await loadSettings();
  } catch (err) {
    showToast('Error saving email configuration: ' + err.message, 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<span class="material-symbols-rounded">save</span> <span>Save & Apply Settings</span>';
    }
  }
}

// ---------------------------------------------------------------------------
// App Deletion Modal & Selective Artifact Cleanup
// ---------------------------------------------------------------------------
const deleteAppModalState = {
  pkg: '',
  isDeleting: false,
  pipelineRunning: false,
};

function initDeleteAppModalListeners() {
  const modal = document.getElementById('modal-delete-app');
  document.getElementById('btn-delete-modal-close-x')?.addEventListener('click', closeDeleteAppModal);
  document.getElementById('btn-delete-cancel')?.addEventListener('click', closeDeleteAppModal);
  document.getElementById('btn-delete-confirm')?.addEventListener('click', confirmDeleteApp);
  ['del-opt-config', 'del-opt-patched', 'del-opt-original', 'del-opt-options'].forEach((id) => {
    document.getElementById(id)?.addEventListener('change', () => {
      setDeleteControlsLocked(deleteAppModalState.isDeleting);
    });
  });
  modal?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-delete-app' && !deleteAppModalState.isDeleting) {
      closeDeleteAppModal();
    }
  });
}

function hasAnyDeleteTargetSelected() {
  return ['del-opt-config', 'del-opt-patched', 'del-opt-original', 'del-opt-options'].some((id) => {
    const cb = document.getElementById(id);
    return Boolean(cb && !cb.disabled && cb.checked);
  });
}

function setDeleteConfigOptionState(configSection) {
  const cb = document.getElementById('del-opt-config');
  const meta = document.getElementById('del-meta-config');
  const row = document.getElementById('del-row-config');
  if (!cb || !meta) return;

  const isConfigured = configSection ? Boolean(configSection.exists) : true;
  const hasRunState = Boolean(configSection?.has_run_state);

  cb.disabled = !isConfigured;
  cb.checked = isConfigured;
  if (row) {
    row.style.opacity = isConfigured ? '1' : '0.55';
    row.style.cursor = isConfigured ? 'pointer' : 'not-allowed';
  }

  if (!isConfigured) {
    meta.textContent = 'Not in config';
  } else if (hasRunState) {
    meta.textContent = 'Configured + logs';
  } else {
    meta.textContent = 'Configured';
  }
}

function setDeleteOptionState(checkboxId, metaId, rowId, section, defaultChecked) {
  const cb = document.getElementById(checkboxId);
  const meta = document.getElementById(metaId);
  const row = document.getElementById(rowId);
  if (!cb || !meta) return;

  const exists = Boolean(section && section.exists);
  const count = Number(section?.file_count || 0);
  const inRegistry = Boolean(section?.in_registry);
  const hasContent = exists || inRegistry;

  cb.disabled = !hasContent;
  cb.checked = hasContent ? defaultChecked : false;
  if (row) {
    row.style.opacity = hasContent ? '1' : '0.55';
    row.style.cursor = hasContent ? 'pointer' : 'not-allowed';
  }

  if (!hasContent) {
    meta.textContent = 'None on disk';
  } else if (count === 0 && inRegistry) {
    meta.textContent = 'In feed only';
  } else if (count === 0) {
    meta.textContent = 'Empty folder';
  } else {
    meta.textContent = `${count} file${count === 1 ? '' : 's'} · ${section.formatted_size || '0 B'}`;
  }
}

function showDeleteError(msg) {
  const box = document.getElementById('delete-error-box');
  const text = document.getElementById('delete-error-text');
  if (!box || !text) return;
  if (!msg) {
    box.classList.add('hidden');
    text.textContent = '';
  } else {
    text.textContent = msg;
    box.classList.remove('hidden');
  }
}

function setDeleteControlsLocked(locked) {
  deleteAppModalState.isDeleting = locked;
  const closeX = document.getElementById('btn-delete-modal-close-x');
  const cancelBtn = document.getElementById('btn-delete-cancel');
  const confirmBtn = document.getElementById('btn-delete-confirm');
  if (closeX) closeX.disabled = locked;
  if (cancelBtn) cancelBtn.disabled = locked;
  if (confirmBtn) {
    confirmBtn.disabled = locked || deleteAppModalState.pipelineRunning || !hasAnyDeleteTargetSelected();
    confirmBtn.innerHTML = locked
      ? `<span class="material-symbols-rounded" style="font-size: 16px; animation: spin 1s infinite linear;">sync</span><span>Deleting...</span>`
      : `<span class="material-symbols-rounded" style="font-size: 16px;">delete</span><span>Delete Selected</span>`;
  }
}

function closeDeleteAppModal() {
  if (deleteAppModalState.isDeleting) return;
  document.getElementById('modal-delete-app')?.classList.remove('open');
}

async function openDeleteAppModal(pkg) {
  const modal = document.getElementById('modal-delete-app');
  if (!modal) return;

  const catalogItem = (typeof morpheCatalogData !== 'undefined' && morpheCatalogData && morpheCatalogData[pkg])
    ? morpheCatalogData[pkg]
    : null;
  const friendlyName = catalogItem?.name || getFallbackAppName(pkg);

  deleteAppModalState.pkg = pkg;
  deleteAppModalState.isDeleting = false;
  deleteAppModalState.pipelineRunning = false;

  const titleEl = document.getElementById('delete-modal-app-name');
  const pkgEl = document.getElementById('delete-modal-pkg-name');
  const inlineEl = document.getElementById('delete-modal-pkg-inline');
  const warnEl = document.getElementById('delete-pipeline-warning');

  if (titleEl) titleEl.textContent = `Remove ${friendlyName}`;
  if (pkgEl) pkgEl.textContent = pkg;
  if (inlineEl) inlineEl.textContent = friendlyName || pkg;
  if (warnEl) warnEl.classList.add('hidden');
  showDeleteError('');

  // Reset placeholders while loading artifact sizes
  [
    ['del-opt-config', 'del-meta-config', 'del-row-config', true],
    ['del-opt-patched', 'del-meta-patched', 'del-row-patched', true],
    ['del-opt-original', 'del-meta-original', 'del-row-original', true],
    ['del-opt-options', 'del-meta-options', 'del-row-options', false],
  ].forEach(([cbId, metaId, rowId, checked]) => {
    const cb = document.getElementById(cbId);
    const meta = document.getElementById(metaId);
    const row = document.getElementById(rowId);
    if (cb) {
      cb.disabled = true;
      cb.checked = checked;
    }
    if (meta) meta.textContent = 'Checking...';
    if (row) {
      row.style.opacity = '1';
      row.style.cursor = 'pointer';
    }
  });

  setDeleteControlsLocked(false);
  modal.classList.add('open');

  try {
    const res = await fetch(`/api/config/app/${encodeURIComponent(pkg)}/artifacts`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (deleteAppModalState.pkg !== pkg) return;

    deleteAppModalState.pipelineRunning = Boolean(data.pipeline_running);
    if (warnEl) warnEl.classList.toggle('hidden', !deleteAppModalState.pipelineRunning);

    setDeleteConfigOptionState(data.config);
    setDeleteOptionState('del-opt-patched', 'del-meta-patched', 'del-row-patched', data.patched, true);
    setDeleteOptionState('del-opt-original', 'del-meta-original', 'del-row-original', data.original, true);
    setDeleteOptionState('del-opt-options', 'del-meta-options', 'del-row-options', data.options, false);
    setDeleteControlsLocked(false);
  } catch (e) {
    if (deleteAppModalState.pkg !== pkg) return;
    ['del-meta-config', 'del-meta-patched', 'del-meta-original', 'del-meta-options'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = 'Unknown';
    });
    ['del-opt-config', 'del-opt-patched', 'del-opt-original', 'del-opt-options'].forEach((id) => {
      const cb = document.getElementById(id);
      if (cb) cb.disabled = false;
    });
    setDeleteControlsLocked(false);
  }
}

async function confirmDeleteApp() {
  const pkg = deleteAppModalState.pkg;
  if (!pkg || deleteAppModalState.isDeleting || deleteAppModalState.pipelineRunning) return;

  const deleteConfig = Boolean(document.getElementById('del-opt-config')?.checked);
  const deletePatched = Boolean(document.getElementById('del-opt-patched')?.checked);
  const deleteOriginal = Boolean(document.getElementById('del-opt-original')?.checked);
  const deleteOptions = Boolean(document.getElementById('del-opt-options')?.checked);

  if (!deleteConfig && !deletePatched && !deleteOriginal && !deleteOptions) return;

  showDeleteError('');
  setDeleteControlsLocked(true);

  try {
    const res = await fetch(`/api/config/app/${encodeURIComponent(pkg)}`, {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        delete_config: deleteConfig,
        delete_patched: deletePatched,
        delete_original: deleteOriginal,
        delete_options: deleteOptions,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Deletion failed (HTTP ${res.status})`);
    }

    setDeleteControlsLocked(false);
    closeDeleteAppModal();

    const freedMsg = data.freed_bytes > 0 ? ` (freed ${data.formatted_freed})` : '';
    const actionPrefix = deleteConfig ? `Removed ${pkg}` : `Deleted selected data for ${pkg}`;
    showToast(`${actionPrefix}${freedMsg}`, 'success');

    loadConfig();
    loadStatus();
    if (deletePatched && state.activeTab === 'files') {
      const currentPath = (state.currentFilesPath || '').replace(/^\/+|\/+$/g, '');
      const insideDeleted = currentPath === pkg || currentPath.startsWith(`${pkg}/`);
      loadFiles(insideDeleted ? '' : currentPath);
    }
  } catch (e) {
    setDeleteControlsLocked(false);
    showDeleteError(e.message);
    showToast(`Error deleting app: ${e.message}`, 'error');
  }
}

async function deleteConfigApp(pkg) {
  await openDeleteAppModal(pkg);
}

// ---------------------------------------------------------------------------
// Live Terminal & SSE Log Streaming
// ---------------------------------------------------------------------------
async function triggerPipelineRun() {
  try {
    const res = await fetch('/api/run', { method: 'POST' });
    if (res.status === 409) {
      showToast('A pipeline run is already in progress!', 'warning');
      openTerminalAndConnect();
      return;
    }
    if (!res.ok) throw new Error(`Run trigger returned ${res.status}`);

    showToast('Patching pipeline initiated!', 'success');
    state.status = {
      ...state.status,
      is_running: true,
      active_run: { source: 'manual', package: null },
      active_lock: { source: 'manual', package: null },
    };
    renderStatus(state.status);
    openTerminalAndConnect();
    loadStatus();
  } catch (e) {
    showToast(`Failed to trigger pipeline: ${e.message}`, 'error');
  }
}

function openTerminalAndConnect() {
  const termOutput = document.getElementById('terminal-output');
  if (termOutput) termOutput.innerHTML = '';
  openTerminalModal();
  connectSseStream();
}

function openTerminalModal() {
  document.getElementById('modal-terminal')?.classList.add('open');
  const lockStart = state.status?.active_lock?.started_at;
  state.streamStartTime = lockStart ? (lockStart * 1000) : Date.now();
  startElapsedTimer();
}

function closeTerminalModal() {
  document.getElementById('modal-terminal')?.classList.remove('open');
  if (state.eventSource && !state.status?.is_running) {
    state.eventSource.close();
    state.eventSource = null;
  }
  clearInterval(state.streamTimerInterval);
}

function startElapsedTimer() {
  clearInterval(state.streamTimerInterval);
  const el = document.getElementById('term-time-elapsed');
  state.streamTimerInterval = setInterval(() => {
    if (!state.streamStartTime) return;
    const secs = Math.max(0, Math.floor((Date.now() - state.streamStartTime) / 1000));
    if (el) el.textContent = `Elapsed: ${formatDuration(secs)}`;
  }, 1000);
}

function connectSseStream() {
  if (state.eventSource) {
    state.eventSource.close();
  }

  const output = document.getElementById('terminal-output');
  const badge = document.getElementById('term-status-badge');
  const triggerBadge = document.getElementById('term-trigger-badge');
  const stopBtn = document.getElementById('btn-term-stop');
  setTerminalReportVisible(false);
  if (stopBtn) {
    stopBtn.style.display = 'inline-flex';
    stopBtn.disabled = false;
    stopBtn.className = 'btn btn-danger btn-sm';
    stopBtn.dataset.mode = 'stop';
    stopBtn.innerHTML = '<span class="material-symbols-rounded">stop_circle</span><span>Stop</span>';
  }
  badge.className = 'badge badge-pulse badge-info';
  badge.textContent = 'Streaming';

  if (triggerBadge) {
    const triggerInfo = getRunTriggerInfo(state.status?.active_run || state.status?.active_lock);
    triggerBadge.className = 'badge badge-warning';
    triggerBadge.textContent = triggerInfo.consoleBadgeText;
    triggerBadge.style.display = 'inline-flex';
  }

  const es = new EventSource('/api/run/stream');
  state.eventSource = es;

  es.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      appendTerminalLine(data.line || '');
    } catch (e) {
      appendTerminalLine(event.data);
    }
  };

  es.addEventListener('complete', (event) => {
    const stopBtn = document.getElementById('btn-term-stop');
    if (stopBtn) {
      stopBtn.style.display = 'none';
    }
    setTerminalReportVisible(true);
    const triggerBadge = document.getElementById('term-trigger-badge');
    try {
      const data = JSON.parse(event.data);
      const isSuccess = data.status === 'success';
      const isCancelled = data.returncode === 130 || data.status === 'stopped';
      badge.className = isSuccess ? 'badge badge-success' : 'badge badge-danger';
      badge.textContent = isSuccess ? 'Completed' : (isCancelled ? 'Stopped' : 'Failed');
      if (triggerBadge && (data.package || data.source)) {
        const triggerInfo = getRunTriggerInfo(data);
        triggerBadge.className = 'badge badge-warning';
        triggerBadge.textContent = triggerInfo.consoleBadgeText;
        triggerBadge.style.display = 'inline-flex';
      }
      const durStr = data.duration_formatted || formatDuration(data.duration_seconds);
      appendTerminalLine(`\n[✓] Run completed in ${durStr} (Code: ${data.returncode})`);
    } catch (e) {
      appendTerminalLine('\n[✓] Pipeline finished.');
    }
    es.close();
    state.eventSource = null;
    loadAllData();
  });

  es.onerror = () => {
    // If the server completes and closes cleanly or stream ended
    loadStatus().then(() => {
      if (!state.status?.is_running) {
        badge.className = 'badge badge-success';
        badge.textContent = 'Finished';
        const stopBtn = document.getElementById('btn-term-stop');
        if (stopBtn) {
          stopBtn.style.display = 'none';
        }
        setTerminalReportVisible(true);
      }
    });
  };
}

async function stopRunningPipeline() {
  const btn = document.getElementById('btn-term-stop');

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="material-symbols-rounded">hourglass_empty</span><span>Stopping...</span>';
  }

  try {
    const res = await fetch('/api/run/stop', { method: 'POST' });
    const data = await res.json().catch(() => ({}));

    if (res.ok) {
      showToast('Pipeline stopped', 'info');
      if (btn) btn.style.display = 'none';
      const badge = document.getElementById('term-status-badge');
      if (badge) {
        badge.className = 'badge badge-danger';
        badge.textContent = 'Stopped';
      }
      await loadAllData();
    } else {
      const errorMsg = data.message || (typeof data.detail === 'string' ? data.detail : (data.detail?.message || 'Failed to stop'));
      showToast(`Stop request: ${errorMsg}`, 'warning');
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '<span class="material-symbols-rounded">stop_circle</span><span>Stop</span>';
      }
    }
  } catch (err) {
    showToast(`Failed to stop pipeline: ${err.message}`, 'error');
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '<span class="material-symbols-rounded">stop_circle</span><span>Stop</span>';
    }
  }
}

function appendTerminalLine(text, targetId = 'terminal-output') {
  const output = document.getElementById(targetId);
  if (!output) return;

  const div = document.createElement('div');
  div.className = 'terminal-line';

  // Strip leading whitespace, newlines, and box-drawing tree characters to identify tags
  const clean = text.replace(/^[\s\r\n\u2500-\u257F\u00A0]+/, '');

  if (clean.startsWith('[*]')) {
    div.classList.add('log-info');
  } else if (clean.startsWith('[✓]') || clean.startsWith('[✔]')) {
    div.classList.add('log-success');
  } else if (clean.startsWith('[!]')) {
    div.classList.add('log-warning');
  } else if (clean.startsWith('[✗]') || clean.startsWith('[x]') || clean.startsWith('[X]')) {
    div.classList.add('log-error');
  } else if (text.includes('[✓]') || text.includes('[✔]')) {
    div.classList.add('log-success');
  } else if (text.includes('[✗]')) {
    div.classList.add('log-error');
  } else if (text.includes('[!]')) {
    div.classList.add('log-warning');
  } else if (text.includes('[*]')) {
    div.classList.add('log-info');
  } else if (/\b\[(ERROR|CRITICAL)\]/i.test(text)) {
    div.classList.add('log-error');
  } else if (/\b\[WARNING\]/i.test(text)) {
    div.classList.add('log-warning');
  } else if (/\b\[INFO\]/i.test(text)) {
    div.classList.add('log-info');
  } else if (/\b\[DEBUG\]/i.test(text)) {
    div.classList.add('log-debug');
  }

  // Prominently highlight core patch milestones
  if (text.includes('Successfully patched')) {
    div.classList.add('log-success', 'log-patch-success');
  } else if (text.includes('Morphe CLI failed') || text.includes('All attempts failed for')) {
    div.classList.remove('log-warning');
    div.classList.add('log-error', 'log-patch-error');
  }

  div.textContent = text;
  output.appendChild(div);

  if (targetId === 'terminal-output') {
    const autoScroll = document.getElementById('term-autoscroll')?.checked;
    if (autoScroll) {
      output.scrollTop = output.scrollHeight;
    }
  }
}

function copyTerminalOutput() {
  const text = document.getElementById('terminal-output')?.innerText || '';
  copyToClipboard(text, 'Logs copied to clipboard', 'Failed to copy logs');
}

async function copyDebugLog() {
  try {
    const res = await fetch('/api/run/debug-log');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!data.available || !data.content) {
      showToast('No debug log file found on disk yet.', 'warning');
      return;
    }
    const label = data.filename ? `Copied debug log (${data.filename}, ${data.line_count} lines)` : 'Debug log copied to clipboard';
    copyToClipboard(data.content, label, 'Failed to copy debug log');
  } catch (err) {
    showToast(`Could not load debug log: ${err.message}`, 'error');
  }
}

let lastRunLogLoaded = false;
let lastRunHasDebugLog = false;
let lastRunDebugLogFile = null;

async function openLastRunLogModal() {
  // If pipeline is actively running, open live terminal and connect SSE
  if (state.status?.is_running) {
    openTerminalAndConnect();
    return;
  }

  await openLastRunSummaryModal();
}

function closeLastRunSummaryModal() {
  document.getElementById('modal-last-run-summary')?.classList.remove('open');
}

function updateLastRunLogActionButtons(tabName) {
  const isLogs = tabName === 'logs';
  document.getElementById('btn-lrs-copy-log')?.classList.toggle('hidden', !isLogs);
  const debugBtn = document.getElementById('btn-lrs-copy-debug-log');
  if (debugBtn) {
    debugBtn.classList.toggle('hidden', !(isLogs && lastRunHasDebugLog));
    if (lastRunDebugLogFile) {
      debugBtn.title = `Copy detailed debug log (${lastRunDebugLogFile})`;
    }
  }
}

function switchLastRunSummaryTab(tabName) {
  document.querySelectorAll('#modal-last-run-summary .modal-tab-item').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.lrsTab === tabName);
  });
  document.getElementById('lrs-tab-content-summary')?.classList.toggle('hidden', tabName !== 'summary');
  document.getElementById('lrs-tab-content-logs')?.classList.toggle('hidden', tabName !== 'logs');
  updateLastRunLogActionButtons(tabName);

  if (tabName === 'logs' && !lastRunLogLoaded) {
    loadLastRunRawLogsIntoSummaryModal();
  }
}

function toggleLastRunAppCard(btnOrEl) {
  const card = btnOrEl?.closest?.('.lrs-app-card');
  if (!card) return;
  const isOpen = card.classList.toggle('open');
  const summaryBtn = card.querySelector('.lrs-app-summary');
  if (summaryBtn) summaryBtn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
}

function setAllLastRunAppsExpanded(expand) {
  document.querySelectorAll('#modal-last-run-summary .lrs-app-card').forEach(card => {
    card.classList.toggle('open', expand);
    const summaryBtn = card.querySelector('.lrs-app-summary');
    if (summaryBtn) summaryBtn.setAttribute('aria-expanded', expand ? 'true' : 'false');
    card.querySelectorAll('.lrs-sub-dropdown').forEach(det => {
      det.open = expand;
    });
  });
}

function renderLastRunAppIcon(pkg, cleanName, iconUrl) {
  const resolvedIcon = iconUrl || (typeof morpheCatalogData !== 'undefined' && morpheCatalogData?.[pkg]?.icon_url) || '';
  const displayName = cleanName || getAppDisplayName(pkg);
  if (resolvedIcon) {
    return `<img src="${escapeHtml(resolvedIcon)}" alt="" class="lrs-app-icon" loading="lazy" onerror="this.style.display='none'">`;
  }
  const letter = (displayName || pkg || '?').charAt(0).toUpperCase();
  return `<div class="lrs-app-icon-fallback">${escapeHtml(letter)}</div>`;
}

function renderLastRunReposDropdown(repos, openByDefault = true) {
  const list = Array.isArray(repos) ? repos : [];
  const appliedCount = list.filter(r => r.applied).length;
  const label = appliedCount > 0 && appliedCount < list.length
    ? `Repositories (${appliedCount} Applied / ${list.length} Scanned)`
    : `Repositories (${list.length})`;

  const rowsHtml = list.length === 0
    ? `<div style="font-size: 0.78rem; color: var(--text-dim);">No repository details recorded.</div>`
    : list.map(r => {
        const repoUrl = formatRepoUrl(r.url || r.slug);
        const slug = r.slug || cleanRepoSlug(r.url) || 'Repository';
        const channel = r.channel || 'latest';
        const verTag = r.version
          ? `<span class="badge badge-secondary lrs-repo-ver" title="Patch bundle v${escapeHtml(r.version)}">v${escapeHtml(r.version)}</span>`
          : `<span class="lrs-repo-ver-empty">—</span>`;
        const chTag = `<span class="badge ${channel === 'pre-release' ? 'badge-warning' : 'badge-info'} lrs-repo-ch">${escapeHtml(channel)}</span>`;
        const statusTag = r.applied
          ? `<span class="badge badge-success lrs-repo-status"><span class="material-symbols-rounded" style="font-size: 12px;">check_circle</span> Applied</span>`
          : `<span class="badge badge-secondary lrs-repo-status" title="Scanned during this run, not applied in final build"><span class="material-symbols-rounded" style="font-size: 12px;">remove_circle_outline</span> Not Applied</span>`;
        return `
          <div class="lrs-repo-row">
            <a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener noreferrer" class="lrs-repo-link" onclick="event.stopPropagation()">
              <span class="material-symbols-rounded" style="font-size: 15px; flex-shrink: 0;">source</span>
              <span class="lrs-repo-slug">${escapeHtml(slug)}</span>
            </a>
            <div class="lrs-repo-meta">
              ${verTag}
              ${chTag}
              ${statusTag}
            </div>
          </div>
        `;
      }).join('');

  return `
    <details class="lrs-sub-dropdown"${openByDefault ? ' open' : ''}>
      <summary>
        <span>${escapeHtml(label)}</span>
        <span class="material-symbols-rounded lrs-sub-chevron">expand_more</span>
      </summary>
      <div class="lrs-sub-body">${rowsHtml}</div>
    </details>
  `;
}

function renderLastRunPatchesDropdown(patches, openByDefault = true) {
  const list = Array.isArray(patches) ? patches : [];
  const rowsHtml = list.length === 0
    ? `<div style="font-size: 0.78rem; color: var(--text-dim);">No applied patch names recorded in patched.json or result.json.</div>`
    : list.map(p => {
        const name = p.name || 'Patch';
        const ownerChip = p.owner ? formatPatchOwnerChip(p.owner) : '';
        const aliasHtml = p.alias && p.alias.toLowerCase() !== name.toLowerCase()
          ? `<span style="font-size: 0.72rem; color: var(--text-dim);">(alias: ${escapeHtml(p.alias)})</span>`
          : '';
        let optsHtml = '';
        if (Array.isArray(p.options) && p.options.length > 0) {
          optsHtml = formatPatchOptions(p.options);
        } else if (p.options && typeof p.options === 'object') {
          const pairs = Object.entries(p.options).map(([k, v]) => ({ key: k, value: v }));
          optsHtml = formatPatchOptions(pairs);
        }
        return `
          <div class="lrs-patch-row">
            <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
              <span class="material-symbols-rounded" style="font-size: 14px; color: var(--color-success); flex-shrink: 0;">check</span>
              <span style="font-weight: 500; color: var(--text-main);">${escapeHtml(name)}</span>
              ${aliasHtml}
              ${optsHtml}
            </div>
            <div style="display: flex; align-items: center; gap: 6px;">
              ${ownerChip}
            </div>
          </div>
        `;
      }).join('');

  return `
    <details class="lrs-sub-dropdown"${openByDefault ? ' open' : ''}>
      <summary>
        <span>Applied Patches (${list.length})</span>
        <span class="material-symbols-rounded lrs-sub-chevron">expand_more</span>
      </summary>
      <div class="lrs-sub-body">${rowsHtml}</div>
    </details>
  `;
}

function renderLastRunAttemptsDropdown(attempts, openByDefault = false) {
  const list = Array.isArray(attempts) ? attempts : [];
  if (list.length === 0) return '';
  const cardsHtml = list.map((att, idx) => renderAttemptCard(att, idx, list.length, null)).join('');
  return `
    <details class="lrs-sub-dropdown"${openByDefault ? ' open' : ''}>
      <summary>
        <span>Attempt History (${list.length})</span>
        <span class="material-symbols-rounded lrs-sub-chevron">expand_more</span>
      </summary>
      <div class="lrs-sub-body">${cardsHtml}</div>
    </details>
  `;
}

function renderLastRunPatchedCard(app, expandedByDefault = false) {
  const displayName = app.clean_name || getAppDisplayName(app.package);
  const iconHtml = renderLastRunAppIcon(app.package, displayName, app.icon_url);
  const appliedRepoCount = (app.repos || []).filter(r => r.applied).length;
  const totalRepoCount = (app.repos || []).length;
  const patchCount = (app.applied_patches || []).length;
  const stratPill = `Strategy ${app.strategy || 1} • Attempt ${app.attempt || 1}`;
  const repoSummary = totalRepoCount > 0 ? `${appliedRepoCount}/${totalRepoCount} repos` : '0 repos';
  const openClass = expandedByDefault ? ' open' : '';

  const shaShort = app.sha256 ? `${app.sha256.slice(0, 12)}…` : null;
  const downloadBtn = app.download_url
    ? `<a href="${escapeHtml(app.download_url)}" download class="btn btn-secondary btn-sm" style="font-size: 0.72rem; padding: 3px 9px;" onclick="event.stopPropagation()"><span class="material-symbols-rounded" style="font-size: 14px;">download</span><span>Download APK</span></a>`
    : '';
  const resultBtn = app.result_json_url
    ? `<button type="button" class="btn btn-secondary btn-sm" style="font-size: 0.72rem; padding: 3px 9px;" onclick="event.stopPropagation(); viewResultJson('${escapeHtml(app.result_json_url)}', 'result.json', '${escapeHtml(`${app.package}/${app.version}`)}')"><span class="material-symbols-rounded" style="font-size: 14px;">data_object</span><span>result.json</span></button>`
    : '';

  return `
    <div class="lrs-app-card lrs-app-success${openClass}">
      <button type="button" class="lrs-app-summary" aria-expanded="${expandedByDefault ? 'true' : 'false'}" onclick="toggleLastRunAppCard(this)">
        <div class="lrs-app-identity">
          ${iconHtml}
          <div class="lrs-app-titles">
            <div class="lrs-app-name-row">
              <span class="lrs-app-name">${escapeHtml(displayName)}</span>
              <span class="badge-version">v${escapeHtml(app.version || 'latest')}</span>
              <span class="badge badge-secondary" style="font-size: 0.6875rem;">${escapeHtml(app.arch || 'arm64-v8a')}</span>
            </div>
            <div class="lrs-app-pkg">${escapeHtml(app.package)}</div>
          </div>
        </div>
        <div class="lrs-app-right">
          <span class="badge-attempt-count">${escapeHtml(stratPill)}</span>
          <span class="badge badge-success" style="font-size: 0.72rem;">✓ ${patchCount} ${patchCount === 1 ? 'patch' : 'patches'} • ${escapeHtml(repoSummary)}</span>
          <span class="material-symbols-rounded lrs-app-chevron">expand_more</span>
        </div>
      </button>
      <div class="lrs-app-body">
        ${renderLastRunReposDropdown(app.repos, true)}
        ${renderLastRunPatchesDropdown(app.applied_patches, true)}
        ${renderLastRunAttemptsDropdown(app.attempts, (app.attempts || []).length > 1)}
        <div class="lrs-artifact-bar">
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-family: var(--font-mono);">
            ${app.file_size ? `<span>Size: <strong style="color: var(--text-main);">${escapeHtml(app.file_size)}</strong></span>` : ''}
            ${shaShort ? `<span title="${escapeHtml(app.sha256)}">SHA-256: <strong style="color: var(--text-main);">${escapeHtml(shaShort)}</strong></span>` : ''}
            ${app.morphe_desktop_version ? `<span>Morphe: <strong style="color: var(--text-main);">v${escapeHtml(app.morphe_desktop_version)}</strong></span>` : ''}
          </div>
          <div style="display: flex; gap: 6px; align-items: center;">
            ${resultBtn}
            ${downloadBtn}
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderLastRunFailedCard(app, expandedByDefault = false) {
  const displayName = app.clean_name || getAppDisplayName(app.package);
  const iconHtml = renderLastRunAppIcon(app.package, displayName, app.icon_url);
  const attCount = (app.attempts || []).length;
  const targets = (app.target_versions || []).map(v => `v${escapeHtml(v)}`).join(', ');
  const openClass = expandedByDefault ? ' open' : '';

  return `
    <div class="lrs-app-card lrs-app-failed${openClass}">
      <button type="button" class="lrs-app-summary" aria-expanded="${expandedByDefault ? 'true' : 'false'}" onclick="toggleLastRunAppCard(this)">
        <div class="lrs-app-identity">
          ${iconHtml}
          <div class="lrs-app-titles">
            <div class="lrs-app-name-row">
              <span class="lrs-app-name">${escapeHtml(displayName)}</span>
              ${targets ? `<span class="badge-version" title="Target version(s)">${targets}</span>` : ''}
              <span class="badge badge-secondary" style="font-size: 0.6875rem;">${escapeHtml(app.arch || 'arm64-v8a')}</span>
            </div>
            <div class="lrs-app-pkg">${escapeHtml(app.package)}</div>
          </div>
        </div>
        <div class="lrs-app-right">
          <span class="badge badge-danger" style="font-size: 0.72rem;">Failed • ${attCount} ${attCount === 1 ? 'attempt' : 'attempts'}</span>
          <span class="material-symbols-rounded lrs-app-chevron">expand_more</span>
        </div>
      </button>
      <div class="lrs-app-body">
        ${renderLastRunReposDropdown(app.repos, false)}
        ${renderLastRunAttemptsDropdown(app.attempts, true)}
      </div>
    </div>
  `;
}

async function openLastRunSummaryModal() {
  const modal = document.getElementById('modal-last-run-summary');
  if (!modal) return;

  lastRunLogLoaded = false;
  const logContainer = document.getElementById('lrs-terminal-output');
  if (logContainer) {
    logContainer.innerHTML = '<div class="terminal-line log-info">[*] Fetching execution log...</div>';
  }

  modal.classList.add('open');
  switchLastRunSummaryTab('summary');

  const statusBadge = document.getElementById('lrs-status-badge');
  const triggerBadge = document.getElementById('lrs-trigger-badge');
  const htmlReportBtn = document.getElementById('btn-lrs-html-report');
  const noticeBanner = document.getElementById('lrs-notice-banner');
  const controlsBar = document.getElementById('lrs-controls-bar');
  const failedSection = document.getElementById('lrs-failed-section');
  const patchedSection = document.getElementById('lrs-patched-section');
  const footerMeta = document.getElementById('lrs-footer-meta');

  if (statusBadge) {
    statusBadge.className = 'badge badge-pulse badge-info';
    statusBadge.textContent = 'Loading...';
  }
  if (triggerBadge) triggerBadge.style.display = 'none';
  if (htmlReportBtn) htmlReportBtn.style.display = 'none';
  if (noticeBanner) {
    noticeBanner.className = 'hidden lrs-notice-banner';
    noticeBanner.innerHTML = '';
  }
  if (controlsBar) controlsBar.classList.add('hidden');
  if (failedSection) failedSection.classList.add('hidden');
  if (patchedSection) patchedSection.classList.add('hidden');

  try {
    const res = await fetch('/api/run/summary');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    const runInfo = data.run_info || state.status?.last_run || {};
    const outcome = runInfo.outcome || runInfo.status || 'unknown';
    const counts = data.counts || { patched: 0, failed: 0, total_attempts: 0 };

    if (statusBadge) {
      if (outcome === 'success') {
        statusBadge.className = 'badge badge-success';
        statusBadge.textContent = 'Completed';
      } else if (outcome === 'partial') {
        statusBadge.className = 'badge badge-warning';
        statusBadge.textContent = 'Partial Pass';
      } else if (outcome === 'up_to_date') {
        statusBadge.className = 'badge badge-success';
        statusBadge.textContent = 'Up to Date';
      } else if (outcome === 'stopped') {
        statusBadge.className = 'badge badge-warning';
        statusBadge.textContent = 'Stopped';
      } else if (outcome === 'failed') {
        statusBadge.className = 'badge badge-danger';
        statusBadge.textContent = 'Failed';
      } else {
        statusBadge.className = 'badge badge-secondary';
        statusBadge.textContent = data.has_run ? String(outcome) : 'No Runs';
      }
    }

    if (triggerBadge && data.has_run && (runInfo.source || runInfo.package)) {
      const triggerInfo = getRunTriggerInfo(runInfo);
      triggerBadge.className = 'badge badge-warning';
      triggerBadge.textContent = runInfo.source === 'cli' ? 'Trigger: CLI' : triggerInfo.consoleBadgeText;
      triggerBadge.style.display = 'inline-flex';
    }

    if (htmlReportBtn) {
      htmlReportBtn.style.display = data.has_html_report ? 'inline-flex' : 'none';
    }
    lastRunHasDebugLog = Boolean(data.has_debug_log);
    lastRunDebugLogFile = data.debug_log_file || null;
    const activeTab = document.querySelector('#modal-last-run-summary .modal-tab-item.active')?.dataset?.lrsTab || 'summary';
    updateLastRunLogActionButtons(activeTab);

    const patchedEl = document.getElementById('lrs-count-patched');
    const failedEl = document.getElementById('lrs-count-failed');
    const attemptsEl = document.getElementById('lrs-count-attempts');
    const durationEl = document.getElementById('lrs-duration-val');
    const finishedSubEl = document.getElementById('lrs-finished-sub');

    if (patchedEl) patchedEl.textContent = data.report_available ? String(counts.patched ?? 0) : '—';
    if (failedEl) {
      failedEl.textContent = data.report_available ? String(counts.failed ?? 0) : '—';
      failedEl.style.color = (counts.failed > 0) ? 'var(--color-danger)' : 'var(--text-dim)';
    }
    if (attemptsEl) attemptsEl.textContent = data.report_available ? String(counts.total_attempts ?? 0) : '—';
    if (durationEl) {
      durationEl.textContent = runInfo.duration_formatted || formatDuration(runInfo.duration_seconds);
    }
    if (finishedSubEl) {
      finishedSubEl.textContent = runInfo.finished_at_formatted || (runInfo.source ? `Source: ${runInfo.source}` : '');
    }
    if (footerMeta) {
      footerMeta.textContent = runInfo.run_id ? `Run ID: ${runInfo.run_id}` : 'Last run summary';
    }

    if (!data.has_run) {
      if (noticeBanner) {
        noticeBanner.className = 'lrs-notice-banner';
        noticeBanner.innerHTML = `
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="material-symbols-rounded" style="color: var(--primary-cyan);">info</span>
            <span>No previous pipeline execution has been recorded yet. Click <strong>Run Now</strong> to start your first build.</span>
          </div>
        `;
      }
      return;
    }

    if (!data.report_available) {
      if (noticeBanner) {
        noticeBanner.className = 'lrs-notice-banner lrs-notice-warn';
        noticeBanner.innerHTML = `
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="material-symbols-rounded" style="color: var(--color-warning);">warning</span>
            <span>${escapeHtml(data.report_unavailable_reason || 'No structured build report was generated for this run.')}</span>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="switchLastRunSummaryTab('logs')">
            <span class="material-symbols-rounded" style="font-size: 15px;">terminal</span>
            <span>View Console Log</span>
          </button>
        `;
      }
      return;
    }

    const failedApps = data.failed_apps || [];
    const patchedApps = data.patched_apps || [];

    if (failedApps.length === 0 && patchedApps.length === 0) {
      if (noticeBanner) {
        noticeBanner.className = 'lrs-notice-banner';
        noticeBanner.innerHTML = `
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="material-symbols-rounded" style="color: var(--color-success);">check_circle</span>
            <span>All configured packages were already up to date — no new builds or patch attempts were needed.</span>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="switchLastRunSummaryTab('logs')">
            <span class="material-symbols-rounded" style="font-size: 15px;">terminal</span>
            <span>View Console Log</span>
          </button>
        `;
      }
      return;
    }

    if (controlsBar) {
      controlsBar.classList.remove('hidden');
    }

    if (failedApps.length > 0 && failedSection) {
      failedSection.classList.remove('hidden');
      const fCountEl = document.getElementById('lrs-failed-section-count');
      if (fCountEl) fCountEl.textContent = String(failedApps.length);
      const fListEl = document.getElementById('lrs-failed-list');
      if (fListEl) {
        fListEl.innerHTML = failedApps.map(app => renderLastRunFailedCard(app, false)).join('');
      }
    }

    if (patchedApps.length > 0 && patchedSection) {
      patchedSection.classList.remove('hidden');
      const pCountEl = document.getElementById('lrs-patched-section-count');
      if (pCountEl) pCountEl.textContent = String(patchedApps.length);
      const pListEl = document.getElementById('lrs-patched-list');
      if (pListEl) {
        pListEl.innerHTML = patchedApps.map(app => renderLastRunPatchedCard(app, false)).join('');
      }
    }
  } catch (err) {
    console.error('Failed to load last run summary:', err);
    if (statusBadge) {
      statusBadge.className = 'badge badge-danger';
      statusBadge.textContent = 'Error';
    }
    if (noticeBanner) {
      noticeBanner.className = 'lrs-notice-banner lrs-notice-warn';
      noticeBanner.innerHTML = `
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="material-symbols-rounded" style="color: var(--color-danger);">error</span>
          <span>Could not load last run summary: ${escapeHtml(err.message)}</span>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" onclick="switchLastRunSummaryTab('logs')">
          <span class="material-symbols-rounded" style="font-size: 15px;">terminal</span>
          <span>View Console Log</span>
        </button>
      `;
    }
  }
}

async function loadLastRunRawLogsIntoSummaryModal() {
  const output = document.getElementById('lrs-terminal-output');
  if (!output) return;
  output.innerHTML = '<div class="terminal-line log-info">[*] Fetching execution log of the last run...</div>';

  try {
    const res = await fetch('/api/run/logs');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    output.innerHTML = '';

    if (typeof data.has_debug_log === 'boolean') {
      lastRunHasDebugLog = data.has_debug_log;
      lastRunDebugLogFile = data.debug_log_file || lastRunDebugLogFile;
      updateLastRunLogActionButtons('logs');
    }

    const lastRun = data.run_info || state.status?.last_run;
    const lines = data.lines || [];
    if (lines.length === 0) {
      if (lastRun) {
        appendTerminalLine(`[*] AutoMorph Last Pipeline Run (${lastRun.source || 'pipeline'})`, 'lrs-terminal-output');
        appendTerminalLine(`[*] Status: ${lastRun.status || 'unknown'}`, 'lrs-terminal-output');
        appendTerminalLine(`[*] Duration: ${lastRun.duration_formatted || formatDuration(lastRun.duration_seconds || lastRun.duration)}`, 'lrs-terminal-output');
        appendTerminalLine(`[*] No verbose console log file is currently saved on disk for this run.`, 'lrs-terminal-output');
      } else {
        appendTerminalLine('[*] No previous pipeline execution logs found.', 'lrs-terminal-output');
      }
    } else {
      for (const line of lines) {
        appendTerminalLine(typeof line === 'string' ? line : (line.line || ''), 'lrs-terminal-output');
      }
    }
    lastRunLogLoaded = true;
  } catch (err) {
    output.innerHTML = '';
    appendTerminalLine(`[✗] Could not load last execution log: ${err.message}`, 'lrs-terminal-output');
  }
}

// ---------------------------------------------------------------------------
// "Add Package" Multi-Step Wizard Logic
// ---------------------------------------------------------------------------
function openAddPackageWizard() {
  state.wizard = {
    step: 1,
    selectedPackage: '',
    selectedAppName: '',
    selectedIconUrl: '',
    isCustomPackage: false,
    suggestedRepos: [],
    repos: new Set(),
    repoChannels: {},
    aliases: [],
    lastLoadedPackage: '',
  };
  state.wizardPatches = {
    repoPatches: {},
    patchSearch: '',
    patchFilter: 'all',
    scopeFilter: 'all',
    selectedRepoOwner: 'all',
  };

  const aliasesList = document.getElementById('wiz-aliases-list');
  if (aliasesList) aliasesList.innerHTML = '';

  const wizArchSel = document.getElementById('wiz-app-arch');
  const wizArchBadge = document.getElementById('wiz-arch-badge');
  const sysArch = state.systemArch || 'arm64-v8a';
  if (wizArchSel) wizArchSel.value = sysArch;
  if (wizArchBadge) {
    wizArchBadge.className = 'badge';
    wizArchBadge.textContent = 'System Default';
  }

  updateWizardStepView(1);
  document.getElementById('modal-wizard')?.classList.add('open');
  searchCatalog(''); // Initial empty search
}

function openWizardLoadingModal(title, subtitle) {
  const modal = document.getElementById('modal-wizard-loading');
  if (!modal) return;
  const titleEl = document.getElementById('wiz-loading-title');
  const subEl = document.getElementById('wiz-loading-subtitle');
  if (titleEl && title) titleEl.textContent = title;
  if (subEl && subtitle) subEl.textContent = subtitle;
  modal.classList.add('open');
}

function updateWizardLoadingModal(title, subtitle) {
  const titleEl = document.getElementById('wiz-loading-title');
  const subEl = document.getElementById('wiz-loading-subtitle');
  if (titleEl && title) titleEl.textContent = title;
  if (subEl && subtitle) subEl.textContent = subtitle;
}

function closeWizardLoadingModal() {
  document.getElementById('modal-wizard-loading')?.classList.remove('open');
}

function closeWizardModal() {
  closeWizardLoadingModal();
  document.getElementById('modal-wizard')?.classList.remove('open');
}

function updateWizardStepView(step) {
  state.wizard.step = step;

  // Indicators
  for (let i = 1; i <= 5; i++) {
    const ind = document.getElementById(`wiz-step-ind-${i}`);
    const content = document.getElementById(`wiz-step-${i}`);

    if (ind) {
      ind.classList.toggle('active', i === step);
      ind.classList.toggle('done', i < step);
    }
    if (content) {
      content.classList.toggle('hidden', i !== step);
    }
  }

  // Back/Next/Save buttons
  const btnBack = document.getElementById('btn-wiz-back');
  const btnNext = document.getElementById('btn-wiz-next');
  const btnSave = document.getElementById('btn-wiz-save');

  if (btnBack) btnBack.disabled = (step === 1);
  if (btnNext) btnNext.classList.toggle('hidden', step === 5);
  if (btnSave) btnSave.classList.toggle('hidden', step !== 5);

  if (step === 5) {
    generateYamlPreview();
  }
}

function wizardPrevStep() {
  if (state.wizard.step > 1) {
    updateWizardStepView(state.wizard.step - 1);
  }
}

async function wizardNextStep() {
  const step = state.wizard.step;

  // Validation per step
  if (step === 1) {
    if (state.wizard.isCustomPackage) {
      const customPkg = document.getElementById('wiz-custom-pkg-input')?.value.trim();
      if (!customPkg || !customPkg.includes('.')) {
        showToast('Please enter a valid Android package ID (e.g. com.example.app)', 'warning');
        return;
      }
      state.wizard.selectedPackage = customPkg;
      state.wizard.selectedAppName = customPkg;
    } else {
      if (!state.wizard.selectedPackage) {
        showToast('Please select an application from the catalog or enter a custom package', 'warning');
        return;
      }
    }

    // Load repos for selected package
    await loadSuggestedReposForPackage(state.wizard.selectedPackage);
    updateWizardStepView(2);

  } else if (step === 2) {
    // Step 2 -> Step 3: Explicitly sync state.wizard.repos and repoChannels from the DOM
    const checkedInputs = Array.from(document.querySelectorAll('#wiz-suggested-repos-list .repo-select-checkbox:checked'));
    const checkedUrls = checkedInputs.map(input => input.value).filter(Boolean);
    if (checkedUrls.length === 0) {
      showToast('Please select at least one repository.', 'warning');
      return;
    }
    state.wizard.repos = new Set(checkedUrls);
    state.wizard.repoChannels = state.wizard.repoChannels || {};
    document.querySelectorAll('#wiz-suggested-repos-list .repo-prerelease-checkbox').forEach(cb => {
      if (cb.value) {
        state.wizard.repoChannels[cb.value] = cb.checked ? 'pre-release' : 'latest';
      }
    });

    const btnNext = document.getElementById('btn-wiz-next');
    const originalNextHtml = btnNext ? btnNext.innerHTML : '';
    if (btnNext) {
      btnNext.disabled = true;
      btnNext.innerHTML = `<span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> <span>Preparing...</span>`;
    }

    const repoNames = checkedUrls.map(cleanRepoSlug).join(', ');
    openWizardLoadingModal(
      'Preparing Patch Options...',
      `Checking repository cache & loading patches for ${repoNames}...`
    );

    try {
      // Load patch definitions for selected repos
      await loadWizardPatches();
      updateWizardStepView(3);
    } catch (err) {
      console.error('Failed to load wizard patches:', err);
      showToast(`Error preparing patches: ${err.message || err}`, 'error');
    } finally {
      closeWizardLoadingModal();
      if (btnNext) {
        btnNext.disabled = false;
        btnNext.innerHTML = originalNextHtml;
      }
    }

  } else if (step === 3) {
    // Step 3 -> Step 4: Populate/refresh patch aliases
    refreshWizardAliases();
    updateWizardStepView(4);

  } else if (step === 4) {
    // Step 4 -> Step 5: Review preview
    updateWizardStepView(5);
  }
}

function setTerminalReportVisible(visible) {
  const reportBtn = document.getElementById('btn-term-report');
  if (reportBtn) {
    reportBtn.style.display = visible ? 'inline-flex' : 'none';
  }
  const debugBtn = document.getElementById('btn-term-copy-debug');
  if (debugBtn) {
    debugBtn.style.display = visible ? 'inline-flex' : 'none';
  }
}

// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Client-Side Live Morphe Catalog Engine (Direct Browser Fetch)
// ---------------------------------------------------------------------------
const MORPHE_OFFICIAL_REPO_URL = 'https://github.com/MorpheApp/morphe-patches';
const MORPHE_DEFAULT_APPS = {
  'com.google.android.youtube': {
    package: 'com.google.android.youtube',
    name: 'YouTube',
    category: 'Video',
    description: 'Official YouTube app with ad-blocking, background playback, and customization options.',
    icon_url: 'https://play-lh.googleusercontent.com/QNmuZQc9I6Zbe3mWnSr0hycnENqGFCI5p3yE29Hkxtf22T0IWS6zTrpxULLyyjWpB7ONAXDsDQXnXcVWokl3eg=s128-rw',
    patch_count: 85,
  },
  'com.google.android.apps.youtube.music': {
    package: 'com.google.android.apps.youtube.music',
    name: 'YouTube Music',
    category: 'Music & Audio',
    description: 'Official YouTube Music streaming app with ad-free listening and background play.',
    icon_url: 'https://play-lh.googleusercontent.com/MyptZXmcCyF59phIWPsNCfHq6zSO_ojEdw_4rMYYWPOGdikSjqeOXcoszBZ053VYpINe5K7ZR9KV1nkFWgxdOw=s128-rw',
    patch_count: 25,
  },
  'com.reddit.frontpage': {
    package: 'com.reddit.frontpage',
    name: 'Reddit',
    category: 'Social & Communication',
    description: 'Discover why people are the best - through real & authentic conversations.',
    icon_url: 'https://play-lh.googleusercontent.com/8FVS0kvM60JwqZWRNzBIlwrZZxJa8vpli8IWaaTo8QXRe1PHmCNJ8UpWoXkGPV3jKEaTY2OVAeYoisOnGJXY=s128-rw',
    patch_count: 20,
  },
};

let morpheCatalogData = null;
let isFetchingMorpheCatalog = false;

async function fetchMorpheCatalog(force = false) {
  if (force) {
    morpheCatalogData = null;
  }
  if (morpheCatalogData) return morpheCatalogData;

  if (isFetchingMorpheCatalog) {
    while (isFetchingMorpheCatalog) {
      await new Promise(r => setTimeout(r, 50));
    }
    return morpheCatalogData;
  }

  isFetchingMorpheCatalog = true;
  try {
    let res;
    try {
      res = await fetch(`/api/catalog${force ? '?refresh=true' : ''}`);
      if (!res.ok) throw new Error(`API catalog HTTP ${res.status}`);
    } catch (apiErr) {
      console.warn('Local catalog API unavailable, falling back to remote Morphe catalog:', apiErr);
      res = await fetch('https://morphe-patches.software/data/bundles.json');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
    }
    const data = await res.json();

    const store = data.store || {};
    const bundles = data.bundles || [];
    const compatibilities = data.compatibilities || [];

    const catalog = {};

    // 1. Populate default apps into catalog
    for (const [defPkg, defInfo] of Object.entries(MORPHE_DEFAULT_APPS)) {
      catalog[defPkg] = {
        package: defPkg,
        name: defInfo.name,
        category: defInfo.category,
        description: defInfo.description,
        icon_url: defInfo.icon_url,
        supported_repos: [],
        repo_details: [],
        patches_by_repo: {},
        _seenRepos: new Set(),
        _seenPatchesByRepo: {},
      };
    }

    // 2. Populate store entries (overriding or supplementing)
    for (const [pkg, sInfo] of Object.entries(store)) {
      if (!pkg || pkg === '__universal__') continue;
      if (!catalog[pkg]) {
        catalog[pkg] = {
          package: pkg,
          name: sInfo.name || pkg,
          category: sInfo.category || 'Other',
          description: sInfo.description || '',
          icon_url: sInfo.iconUrl || '',
          supported_repos: [],
          repo_details: [],
          patches_by_repo: {},
          _seenRepos: new Set(),
          _seenPatchesByRepo: {},
        };
      } else {
        if (sInfo.name && sInfo.name !== pkg) catalog[pkg].name = sInfo.name;
        if (sInfo.iconUrl && !sInfo.iconUrl.includes('6Xy_7_z21b8') && !sInfo.iconUrl.includes('s_5l5Y_P_hYlV')) {
          catalog[pkg].icon_url = sInfo.iconUrl;
        }
        if (sInfo.description) catalog[pkg].description = sInfo.description;
        if (sInfo.category) catalog[pkg].category = sInfo.category;
      }
    }

    // Ensure official default apps always maintain verified icons
    for (const [defPkg, defInfo] of Object.entries(MORPHE_DEFAULT_APPS)) {
      if (catalog[defPkg] && defInfo.icon_url) {
        if (!catalog[defPkg].icon_url || catalog[defPkg].icon_url.includes('6Xy_7_z21b8') || catalog[defPkg].icon_url.includes('s_5l5Y_P_hYlV')) {
          catalog[defPkg].icon_url = defInfo.icon_url;
        }
      }
    }

    function ensureCatalogApp(appPkg) {
      if (!appPkg || appPkg === '__universal__') return null;
      if (!catalog[appPkg]) {
        catalog[appPkg] = {
          package: appPkg,
          name: appPkg,
          category: 'Other',
          description: '',
          icon_url: '',
          supported_repos: [],
          repo_details: [],
          patches_by_repo: {},
          _seenRepos: new Set(),
          _seenPatchesByRepo: {},
        };
      }
      if (!catalog[appPkg].patches_by_repo) catalog[appPkg].patches_by_repo = {};
      if (!catalog[appPkg]._seenPatchesByRepo) catalog[appPkg]._seenPatchesByRepo = {};
      if (!catalog[appPkg]._seenRepos) catalog[appPkg]._seenRepos = new Set(catalog[appPkg].supported_repos || []);
      return catalog[appPkg];
    }

    function linkRepoToApp(appPkg, rUrl, bName, src, patchCnt, isOfficial = false) {
      const app = ensureCatalogApp(appPkg);
      if (!app) return;
      const detail = {
        repo_url: rUrl,
        name: bName,
        source: src,
        patch_count: patchCnt,
      };
      if (!app._seenRepos.has(rUrl)) {
        app._seenRepos.add(rUrl);
        if (isOfficial || rUrl === MORPHE_OFFICIAL_REPO_URL) {
          app.supported_repos.unshift(rUrl);
          app.repo_details.unshift(detail);
        } else {
          app.supported_repos.push(rUrl);
          app.repo_details.push(detail);
        }
      } else if (isOfficial || rUrl === MORPHE_OFFICIAL_REPO_URL) {
        const existingIdx = app.supported_repos.indexOf(rUrl);
        if (existingIdx > 0) {
          app.supported_repos.splice(existingIdx, 1);
          app.supported_repos.unshift(rUrl);
          const oldDetail = app.repo_details.splice(existingIdx, 1)[0] || detail;
          app.repo_details.unshift(oldDetail);
        }
      }
    }

    function attachPatchToApp(appPkg, rUrl, patchObj, isUniversal = false) {
      const app = ensureCatalogApp(appPkg);
      if (!app) return;
      if (!app.patches_by_repo[rUrl]) {
        app.patches_by_repo[rUrl] = [];
        app._seenPatchesByRepo[rUrl] = new Set();
      }
      if (app._seenPatchesByRepo[rUrl].has(patchObj.name)) return;
      app._seenPatchesByRepo[rUrl].add(patchObj.name);

      const isUniv = Boolean(isUniversal || patchObj.isUniversal === true || patchObj.scope === 'universal' || determinePatchScope(patchObj.name, patchObj) === 'universal');
      const isDefault = isUniv ? false : Boolean(patchObj.default === true || patchObj.use === true);
      app.patches_by_repo[rUrl].push({
        name: patchObj.name,
        description: patchObj.description || '',
        default: isDefault,
        use: isDefault,
        isUniversal: isUniv,
        scope: isUniv ? 'universal' : 'app',
        options: patchObj.options || null
      });
    }

    // 3. Link bundles and patches from catalog (community + official bundles)
    for (const bundle of bundles) {
      const source = bundle.source || 'github';
      const repoSlug = bundle.repo || '';
      const repoUrl = formatRepoUrl(source, repoSlug);
      if (!repoUrl) continue;

      const isMorpheOfficial = (repoSlug.toLowerCase() === 'morpheapp/morphe-patches' || repoUrl === MORPHE_OFFICIAL_REPO_URL);
      const bundleName = bundle.name || (isMorpheOfficial ? 'Morphe' : repoSlug);
      const targetApps = bundle.targetApps || [];
      const patches = bundle.patches || [];

      for (const appPkg of targetApps) {
        linkRepoToApp(appPkg, repoUrl, bundleName, source, patches.length, isMorpheOfficial);
      }

      for (const patch of patches) {
        const compKey = patch.compatiblePackagesKey ?? patch.compatibilityKey;
        if (compKey !== undefined && compKey !== null && compatibilities[compKey]) {
          const entries = compatibilities[compKey];
          let isUniversalCompat = false;
          if (Array.isArray(entries)) {
            if (entries.length === 0 || entries.some(e => (typeof e === 'string' ? e : (e?.packageName || e?.package)) === '__universal__')) {
              isUniversalCompat = true;
            }
          }
          if (isUniversalCompat) {
            if (targetApps.length > 0) {
              for (const appPkg of targetApps) {
                attachPatchToApp(appPkg, repoUrl, patch, true);
              }
            }
          } else if (Array.isArray(entries)) {
            for (const entry of entries) {
              const epkg = typeof entry === 'string' ? entry : (entry?.packageName || entry?.package);
              if (epkg && epkg !== '__universal__') {
                linkRepoToApp(epkg, repoUrl, bundleName, source, patches.length, isMorpheOfficial);
                attachPatchToApp(epkg, repoUrl, patch, false);
              }
            }
          }
        } else if (targetApps.length > 0) {
          for (const appPkg of targetApps) {
            attachPatchToApp(appPkg, repoUrl, patch, true);
          }
        }
      }
    }

    // 4. Guarantee official Morphe repository is linked at top for all default apps
    for (const [defPkg, defInfo] of Object.entries(MORPHE_DEFAULT_APPS)) {
      linkRepoToApp(defPkg, MORPHE_OFFICIAL_REPO_URL, 'Morphe', 'github', defInfo.patch_count, true);
    }

    morpheCatalogData = catalog;
    return catalog;
  } catch (err) {
    console.warn('Direct Morphe catalog load failed:', err);
    return null;
  } finally {
    isFetchingMorpheCatalog = false;
  }
}

async function searchCatalog(query) {
  const container = document.getElementById('wiz-catalog-results');
  container.innerHTML = `<div style="text-align: center; padding: 20px; color: var(--text-dim);"><span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> Loading live catalog...</div>`;

  const catalog = await fetchMorpheCatalog();
  if (!catalog) {
    container.innerHTML = `<p style="padding: 16px; color: var(--text-muted); text-align: center;">Could not load live Morphe catalog. You can enter a custom package ID above.</p>`;
    return;
  }

  const q = (query || '').toLowerCase().trim();
  const allApps = Object.values(catalog);

  const DEFAULT_PRIORITY_PKGS = [
    'com.google.android.youtube',
    'com.google.android.apps.youtube.music',
    'com.reddit.frontpage'
  ];

  const items = allApps.filter(item => {
    if (!q) return true;
    const pkgLower = item.package.toLowerCase();
    const nameLower = item.name.toLowerCase();
    if (pkgLower.includes(q) || nameLower.includes(q)) return true;

    // Normalize common aliases: expand 'yt' to 'youtube'
    const qExpanded = q.replace(/\byt\b/g, 'youtube');
    if (pkgLower.includes(qExpanded) || nameLower.includes(qExpanded)) return true;

    // Match multi-word tokens
    const tokens = qExpanded.split(/\s+/).filter(Boolean);
    if (tokens.length > 1 && tokens.every(t => pkgLower.includes(t) || nameLower.includes(t))) return true;

    return false;
  });

  if (items.length === 0) {
    container.innerHTML = `<p style="padding: 16px; color: var(--text-muted); text-align: center;">No catalog apps match "${escapeHtml(query)}". You can use "Custom Package" above.</p>`;
    return;
  }

  // Sort: prefix matches first, or default apps prioritized on empty search
  if (q) {
    const qExpanded = q.replace(/\byt\b/g, 'youtube');
    items.sort((a, b) => {
      const aStarts = a.package.toLowerCase().startsWith(q) || a.name.toLowerCase().startsWith(q) || a.name.toLowerCase().startsWith(qExpanded);
      const bStarts = b.package.toLowerCase().startsWith(q) || b.name.toLowerCase().startsWith(q) || b.name.toLowerCase().startsWith(qExpanded);
      if (aStarts && !bStarts) return -1;
      if (!aStarts && bStarts) return 1;
      return a.name.localeCompare(b.name);
    });
  } else {
    items.sort((a, b) => {
      const aPrio = DEFAULT_PRIORITY_PKGS.indexOf(a.package);
      const bPrio = DEFAULT_PRIORITY_PKGS.indexOf(b.package);
      if (aPrio !== -1 && bPrio === -1) return -1;
      if (aPrio === -1 && bPrio !== -1) return 1;
      if (aPrio !== -1 && bPrio !== -1) return aPrio - bPrio;
      return a.name.localeCompare(b.name);
    });
  }

  const displayList = items.slice(0, 35);
  container.innerHTML = displayList.map(item => {
    const isSelected = (item.package === state.wizard.selectedPackage);
    const icon = item.icon_url ? `<img src="${item.icon_url}" style="width: 32px; height: 32px; border-radius: 6px; object-fit: cover;" onerror="this.src='https://github.com/ghost.png?size=32'">` : `<span class="material-symbols-rounded">android</span>`;

    return `
      <div class="catalog-item-card ${isSelected ? 'selected' : ''}" onclick="selectCatalogApp(this, '${item.package}', '${escapeHtml(item.name)}')" title="${escapeHtml(item.name)} (${item.package})">
        <div class="catalog-item-icon">
          ${icon}
        </div>
        <div class="catalog-item-info">
          <div class="catalog-item-name">${escapeHtml(item.name)}</div>
          <div class="catalog-item-pkg" title="${item.package}">${item.package}</div>
        </div>
        <span class="badge badge-info catalog-item-badge">${item.supported_repos?.length || 0} Repos</span>
      </div>
    `;
  }).join('');
}

function selectCatalogApp(cardEl, pkg, name) {
  if (typeof cardEl === 'string') {
    name = pkg;
    pkg = cardEl;
    cardEl = null;
  }
  state.wizard.selectedPackage = pkg;
  state.wizard.selectedAppName = name;

  document.querySelectorAll('.catalog-item-card').forEach(el => el.classList.remove('selected'));
  if (cardEl && cardEl.classList) {
    cardEl.classList.add('selected');
  } else if (window.event?.currentTarget) {
    window.event.currentTarget.classList.add('selected');
  }
}

async function loadSuggestedReposForPackage(pkg) {
  document.getElementById('wiz-selected-pkg-label').textContent = pkg;
  const list = document.getElementById('wiz-suggested-repos-list');
  list.innerHTML = `<p style="color: var(--text-dim);">Checking compatible repositories...</p>`;

  const catalog = await fetchMorpheCatalog();
  const info = catalog ? catalog[pkg] : null;
  state.wizard.suggestedRepos = (info?.repo_details && info.repo_details.length > 0)
    ? [...info.repo_details]
    : [];

  // Guarantee official Morphe repo is suggested for all Morphe default apps
  if (Object.keys(MORPHE_DEFAULT_APPS).includes(pkg)) {
    if (!state.wizard.suggestedRepos.some(r => r.repo_url === MORPHE_OFFICIAL_REPO_URL)) {
      state.wizard.suggestedRepos.unshift({
        repo_url: MORPHE_OFFICIAL_REPO_URL,
        name: 'Morphe',
        source: 'github',
        patch_count: MORPHE_DEFAULT_APPS[pkg]?.patch_count || 'Default',
      });
    }
  }

  const hasPreviousSelection = (state.wizard.lastLoadedPackage === pkg && state.wizard.repos.size > 0);
  const previouslySelected = hasPreviousSelection ? new Set(state.wizard.repos) : null;

  list.innerHTML = '';
  if (!hasPreviousSelection) {
    state.wizard.repos.clear();
  }
  state.wizard.lastLoadedPackage = pkg;

  const addedUrls = new Set();
  const suggestedInputs = [];
  const globalInputs = [];

  // Update master toolbar count badges
  const globalCountBadge = document.getElementById('wiz-global-count-badge');
  const globalEligible = state.globalRepos.filter(gUrl => !addedUrls.has(gUrl));
  if (globalCountBadge) globalCountBadge.textContent = globalEligible.length;

  const suggestedCountBadge = document.getElementById('wiz-suggested-count-badge');
  if (suggestedCountBadge) suggestedCountBadge.textContent = state.wizard.suggestedRepos.length;

  // 1. Recommended Repositories
  const suggestedSection = document.createElement('div');
  suggestedSection.style.marginBottom = '14px';

  const suggestedHeader = document.createElement('div');
  suggestedHeader.style.cssText = 'display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;';
  suggestedHeader.innerHTML = `
    <div style="font-size: 0.8125rem; font-weight: 700; color: var(--text-dim); text-transform: uppercase;">Recommended Repositories (${state.wizard.suggestedRepos.length})</div>
  `;
  suggestedSection.appendChild(suggestedHeader);

  const suggestedWrap = document.createElement('div');
  suggestedWrap.style.cssText = 'display: flex; flex-direction: column; gap: 8px;';

  if (state.wizard.suggestedRepos.length === 0) {
    suggestedWrap.innerHTML = `<p style="color: var(--text-muted); font-size: 0.8125rem;">No package-specific repos found in catalog. All global repositories are available below.</p>`;
  } else {
    state.wizard.suggestedRepos.forEach(repo => {
      addedUrls.add(repo.repo_url);
      const isChecked = hasPreviousSelection ? previouslySelected.has(repo.repo_url) : true;
      if (!hasPreviousSelection && isChecked) {
        state.wizard.repos.add(repo.repo_url);
      }
      const isOfficial = (repo.repo_url === MORPHE_OFFICIAL_REPO_URL);
      const badgeText = repo.patch_count ? `${repo.patch_count} patches` : (isOfficial ? 'Default' : 'Compatible');
      const el = createRepoCheckboxElement(repo.repo_url, cleanRepoSlug(repo.repo_url), badgeText, isChecked, () => {
        updateWizMasterCheckboxes();
      });
      suggestedInputs.push(el.querySelector('.repo-select-checkbox'));
      suggestedWrap.appendChild(el);
    });
  }
  suggestedSection.appendChild(suggestedWrap);
  list.appendChild(suggestedSection);

  // 2. Other Available Repositories
  const globalSection = document.createElement('div');
  globalSection.style.marginBottom = '14px';

  // Recalculate globalEligible after adding suggested URLs
  const activeGlobalEligible = state.globalRepos.filter(gUrl => !addedUrls.has(gUrl));
  if (globalCountBadge) globalCountBadge.textContent = activeGlobalEligible.length;

  const globalHeader = document.createElement('div');
  globalHeader.style.cssText = 'display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;';
  globalHeader.innerHTML = `
    <div style="font-size: 0.8125rem; font-weight: 700; color: var(--text-dim); text-transform: uppercase;">Other Available Repositories (${activeGlobalEligible.length})</div>
  `;
  globalSection.appendChild(globalHeader);

  const globalWrap = document.createElement('div');
  globalWrap.style.cssText = 'display: flex; flex-direction: column; gap: 8px;';

  activeGlobalEligible.forEach(gUrl => {
    addedUrls.add(gUrl);
    const isChecked = hasPreviousSelection
      ? previouslySelected.has(gUrl)
      : (state.wizard.suggestedRepos.length === 0);
    if (!hasPreviousSelection && isChecked) state.wizard.repos.add(gUrl);
    const item = createRepoCheckboxElement(gUrl, cleanRepoSlug(gUrl), 'Repository', isChecked, () => {
      updateWizMasterCheckboxes();
    });
    globalInputs.push(item.querySelector('.repo-select-checkbox'));
    globalWrap.appendChild(item);
  });
  globalSection.appendChild(globalWrap);
  list.appendChild(globalSection);

  function updateWizMasterCheckboxes() {
    const masterSuggested = document.getElementById('wiz-toggle-all-suggested');
    if (masterSuggested) {
      if (suggestedInputs.length === 0) {
        masterSuggested.checked = false;
        masterSuggested.disabled = true;
        masterSuggested.indeterminate = false;
      } else {
        masterSuggested.disabled = false;
        const checkedCount = suggestedInputs.filter(i => i.checked).length;
        masterSuggested.checked = checkedCount === suggestedInputs.length;
        masterSuggested.indeterminate = checkedCount > 0 && checkedCount < suggestedInputs.length;
      }
    }

    const masterGlobal = document.getElementById('wiz-toggle-all-global');
    if (masterGlobal) {
      if (globalInputs.length === 0) {
        masterGlobal.checked = false;
        masterGlobal.disabled = true;
        masterGlobal.indeterminate = false;
      } else {
        masterGlobal.disabled = false;
        const checkedCount = globalInputs.filter(i => i.checked).length;
        masterGlobal.checked = checkedCount === globalInputs.length;
        masterGlobal.indeterminate = checkedCount > 0 && checkedCount < globalInputs.length;
      }
    }
  }

  updateWizMasterCheckboxes();

  const masterSuggested = document.getElementById('wiz-toggle-all-suggested');
  if (masterSuggested) {
    masterSuggested.onchange = (e) => {
      const isChecked = e.target.checked;
      state.wizard.suggestedRepos.forEach(r => {
        if (isChecked) state.wizard.repos.add(r.repo_url);
        else state.wizard.repos.delete(r.repo_url);
      });
      suggestedInputs.forEach(i => { i.checked = isChecked; });
      updateWizMasterCheckboxes();
    };
  }

  const masterGlobal = document.getElementById('wiz-toggle-all-global');
  if (masterGlobal) {
    masterGlobal.onchange = (e) => {
      const isChecked = e.target.checked;
      activeGlobalEligible.forEach(gUrl => {
        if (isChecked) state.wizard.repos.add(gUrl);
        else state.wizard.repos.delete(gUrl);
      });
      globalInputs.forEach(i => { i.checked = isChecked; });
      updateWizMasterCheckboxes();
    };
  }
}

function addSuggestedRepoItem(repo, isChecked = true) {
  const list = document.getElementById('wiz-suggested-repos-list');
  const slug = cleanRepoSlug(repo.repo_url);
  const badgeText = repo.patch_count ? `${repo.patch_count} patches` : 'Compatible';

  const el = createRepoCheckboxElement(repo.repo_url, slug, badgeText, isChecked);
  list.appendChild(el);
  if (isChecked) state.wizard.repos.add(repo.repo_url);
}

function buildRepoRowElement(targetState, url, label, badgeText, isChecked = false, onToggleChange = null) {
  const isPre = (targetState.repoChannels || {})[url] === 'pre-release';
  const div = document.createElement('div');
  div.className = 'repo-select-row';
  div.style.cssText = 'display: flex; align-items: center; justify-content: space-between; padding: 10px 14px; background: var(--bg-surface-elevated); border: 1px solid var(--border-subtle); border-radius: var(--radius-md); gap: 10px;';

  div.innerHTML = `
    <label style="display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; cursor: pointer;">
      <input type="checkbox" class="repo-select-checkbox" value="${escapeHtml(url)}" ${isChecked ? 'checked' : ''} style="flex-shrink: 0;">
      <span class="repo-row-label" style="font-weight: 600; font-size: 0.875rem;">${escapeHtml(label)}</span>
      <a href="${escapeHtml(formatRepoUrl(url))}" target="_blank" rel="noopener noreferrer" class="repo-row-link" title="Open repository in new tab" onclick="event.stopPropagation()" style="flex-shrink: 0; display: inline-flex; align-items: center;">
        <span class="material-symbols-rounded" style="font-size: 14px;">open_in_new</span>
      </a>
    </label>
    <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
      <label title="Use pre-release patches from this repository" onclick="event.stopPropagation()" style="display: inline-flex; align-items: center; gap: 4px; font-size: 0.75rem; color: var(--text-dim); cursor: pointer; user-select: none;">
        <input type="checkbox" class="repo-prerelease-checkbox" value="${escapeHtml(url)}" ${isPre ? 'checked' : ''}>
        <span>Pre-release</span>
      </label>
      <span class="badge badge-info" style="flex-shrink: 0;">${badgeText}</span>
    </div>
  `;

  div.querySelector('.repo-select-checkbox').addEventListener('change', (e) => {
    if (e.target.checked) {
      targetState.repos.add(url);
    } else {
      targetState.repos.delete(url);
    }
    if (typeof onToggleChange === 'function') onToggleChange();
  });

  div.querySelector('.repo-prerelease-checkbox').addEventListener('change', (e) => {
    targetState.repoChannels = targetState.repoChannels || {};
    targetState.repoChannels[url] = e.target.checked ? 'pre-release' : 'latest';
  });

  return div;
}

function createRepoCheckboxElement(url, label, badgeText, isChecked = false, onToggleChange = null) {
  return buildRepoRowElement(state.wizard, url, label, badgeText, isChecked, onToggleChange);
}

function refreshWizardAliases() {
  const container = document.getElementById('wiz-aliases-list');
  if (!container) return;

  const existingRows = container.querySelectorAll('.alias-mapping-row');
  if (existingRows.length > 0) {
    state.wizard.aliases = readAliasRowsFromDom(container, true);
  }
  const items = Array.isArray(state.wizard?.aliases) ? state.wizard.aliases : [];

  container.innerHTML = '';
  items.forEach(item => {
    renderAliasRow(true, item);
  });
}

function addAliasRow(aliasItem = null) {
  renderAliasRow(true, aliasItem);
  syncAliasDomToState(true);
}

function generateYamlPreview() {
  const pkg = state.wizard.selectedPackage;
  const repos = Array.from(state.wizard.repos);
  const sysArch = state.systemArch || 'arm64-v8a';
  const selectedArch = document.getElementById('wiz-app-arch')?.value || sysArch;

  let yaml = `  - package_name: ${pkg}\n`;

  if (selectedArch && selectedArch !== sysArch) {
    yaml += `    override_arch: ${selectedArch}\n`;
  }

  if (repos.length > 0) {
    const repoChannels = state.wizard.repoChannels || {};
    yaml += `    repos:\n`;
    repos.forEach(r => {
      const isPre = repoChannels[r] === 'pre-release' ? 'True' : 'False';
      yaml += `      - url: ${r}\n`;
      yaml += `        pre-release: ${isPre}\n`;
    });
  }

  // Aliases
  const validAliases = collectAliasData(true);
  if (validAliases.length > 0) {
    yaml += `    patch_aliases:\n`;
    validAliases.forEach(a => {
      yaml += `      - name: ${a.name}\n`;
      yaml += `        aliases:\n`;
      (a.aliases || []).forEach(target => {
        yaml += `          - ${target}\n`;
      });
    });
  }

  document.getElementById('wiz-yaml-preview').textContent = yaml;
}

async function fetchAppOptions(pkg) {
  try {
    const res = await fetch(`/api/options/${encodeURIComponent(pkg)}?_t=${Date.now()}`, { cache: 'no-store' });
    if (res.ok) {
      return await res.json();
    }
  } catch (err) {
    console.warn(`Could not load options for ${pkg}:`, err);
  }
  return { package: pkg, files: {} };
}

async function wizardSubmitApp() {
  const pkg = state.wizard.selectedPackage;
  const repoUrls = Array.from(state.wizard.repos);
  const repoChannels = state.wizard.repoChannels || {};
  const repos = repoUrls.map(u => ({ url: u, 'pre-release': repoChannels[u] === 'pre-release' }));
  const aliases = collectAliasData(true);
  const sysArch = state.systemArch || 'arm64-v8a';
  const selectedArch = document.getElementById('wiz-app-arch')?.value || sysArch;

  const payload = {
    package: pkg,
    repos: repos,
    repo_channels: repoChannels,
    patch_aliases: aliases,
    override_arch: selectedArch,
  };

  const btnSave = document.getElementById('btn-wiz-save');
  if (btnSave) {
    btnSave.disabled = true;
    btnSave.innerHTML = `<span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> <span>Saving...</span>`;
  }

  try {
    const res = await fetch('/api/config/app', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Failed to save app');
    }

    // Save customized options files
    for (const [owner, repoData] of Object.entries(state.wizardPatches.repoPatches)) {
      if (!repoData.patches || repoData.patches.length === 0) continue;
      const patchesPayload = {};
      repoData.patches.forEach(p => {
        patchesPayload[p.name] = {
          enabled: p.enabled,
          ...(p.options ? { options: p.options } : {})
        };
      });

      await fetch(`/api/options/${encodeURIComponent(pkg)}/${encodeURIComponent(owner)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          channel: repoData.channel || 'latest',
          meta: { package: pkg, repo: repoData.repoUrl, channel: repoData.channel || 'latest' },
          patches: patchesPayload
        })
      });
    }

    showToast(`Successfully added ${pkg} to config.yaml and configured patches!`, 'success');
    closeWizardModal();
    loadConfig();
    loadStatus();
  } catch (e) {
    showToast(`Error saving configuration: ${e.message}`, 'error');
  } finally {
    if (btnSave) {
      btnSave.disabled = false;
      btnSave.innerHTML = `<span class="material-symbols-rounded">save</span> <span>Save to config.yaml</span>`;
    }
  }
}

// ---------------------------------------------------------------------------
// Patch Options & Universal Definitions Schema
// ---------------------------------------------------------------------------
const PATCH_KNOWN_OPTIONS = {
  premiumVariant: {
    label: 'premiumVariant',
    description: 'Select subscription tier to unlock',
    type: 'select',
    choices: [
      { value: 'SUPER', label: 'SUPER (Super Duolingo)' },
      { value: 'MAX', label: 'MAX (Duolingo Max with AI)' }
    ]
  },
  installLocation: {
    label: 'installLocation',
    description: 'Target package installation location',
    type: 'select',
    choices: [
      { value: 'auto', label: 'auto (System Default)' },
      { value: 'internal', label: 'internal (Internal Storage)' },
      { value: 'preferExternal', label: 'preferExternal (SD / External)' }
    ]
  },
  timeFormat: {
    label: 'timeFormat',
    description: 'Display clock format',
    type: 'select',
    choices: [
      { value: '12', label: '12-hour clock (AM/PM)' },
      { value: '24', label: '24-hour military clock' }
    ]
  },
  widevineLevel: {
    label: 'widevineLevel',
    description: 'DRM security level spoofing',
    type: 'select',
    choices: [
      { value: 'L1', label: 'L1 (Hardware Enclave)' },
      { value: 'L2', label: 'L2' },
      { value: 'L3', label: 'L3 (Software Fallback)' }
    ]
  },
  securityLevel: {
    label: 'securityLevel',
    description: 'DRM security level',
    type: 'select',
    choices: [
      { value: 'L1', label: 'L1' },
      { value: 'L2', label: 'L2' },
      { value: 'L3', label: 'L3' }
    ]
  },
  hdcpLevel: {
    label: 'hdcpLevel',
    description: 'Content protection enforcement level',
    type: 'select',
    choices: [
      { value: 'HDCP_V1', label: 'HDCP 1.x' },
      { value: 'HDCP_V2', label: 'HDCP 2.0' },
      { value: 'HDCP_V2_2', label: 'HDCP 2.2' },
      { value: 'HDCP_NO_DIGITAL_OUTPUT', label: 'No Digital Output' }
    ]
  },
  runtimeOverlayButtonPosition: {
    label: 'runtimeOverlayButtonPosition',
    description: 'Screen position of floating button',
    type: 'select',
    choices: [
      { value: 'topRight', label: 'Top Right' },
      { value: 'topLeft', label: 'Top Left' },
      { value: 'bottomRight', label: 'Bottom Right' },
      { value: 'bottomLeft', label: 'Bottom Left' }
    ]
  },
  runtimeOverlayButtonShape: {
    label: 'runtimeOverlayButtonShape',
    description: 'Floating button appearance',
    type: 'select',
    choices: [
      { value: 'circle', label: 'Circle' },
      { value: 'rounded', label: 'Rounded' },
      { value: 'square', label: 'Square' }
    ]
  },
  runtimeOverlayTemperatureFormat: {
    label: 'runtimeOverlayTemperatureFormat',
    description: 'Overlay temperature unit',
    type: 'select',
    choices: [
      { value: 'celsius', label: 'Celsius (°C)' },
      { value: 'fahrenheit', label: 'Fahrenheit (°F)' }
    ]
  },
  statusBarIcons: {
    label: 'statusBarIcons',
    description: 'Status bar icon tinting',
    type: 'select',
    choices: [
      { value: 'system', label: 'System Default' },
      { value: 'white', label: 'White / Light' },
      { value: 'black', label: 'Black / Dark' }
    ]
  },
  darkThemeColor: {
    label: 'darkThemeColor',
    description: 'Dark mode tinting palette',
    type: 'select',
    choices: [
      { value: 'in-app', label: 'Default App Dark' },
      { value: 'black', label: 'Black' },
      { value: 'amoled', label: 'AMOLED Pure Black (#000000)' },
      { value: 'pitch_black', label: 'Pitch Black' }
    ]
  },
  startupToastDuration: {
    label: 'startupToastDuration',
    description: 'Toast display duration',
    type: 'select',
    choices: [
      { value: 'short', label: 'Short' },
      { value: 'long', label: 'Long' }
    ]
  }
};

const KNOWN_UNIVERSAL_PATCH_NAMES = new Set([
  'clone app',
  'clone',
  'change package name',
  'change installer source',
  'spoof installer source',
  'installer source',
  'installer source check',
  'disable play store updates',
  'disable play store update',
  'disable play updates',
  'disable play update',
  'disable play update check',
  'hide app icon',
  'remove app icon',
  'change app icon',
  'change app name',
  'rename app',
  'enable debug',
  'enable debug mode',
  'enable android debugging',
  'enable webview debugging',
  'enable debugging',
  'make app debuggable',
  'spoof signature',
  'spoof app signature',
  'spoof signature verification',
  'spoof signature match',
  'spoof install source',
  'spoof play store install source',
  'spoof device model',
  'spoof build fingerprint',
  'spoof wi-fi connection',
  'spoof sim provider',
  'spoof telephony ids',
  'spoof advertising id',
  'spoof play integrity',
  'provide original app certificate',
  'fix firebase after re-signing',
  'microg integration',
  'gmscore support',
  'gmscore support (microg)',
  'disable pairip license check',
  'disable pairip protection',
  'bypass pairip license check',
  'custom branding',
  'predictive back gesture',
  'hex',
  'remove screenshot restriction',
  'remove screenshot detection',
  'allow screenshots',
  'disable secure flag',
  'bypass root check',
  'disable root checks',
  'bypass adb/developer options detection',
  'bypass emulator detection',
  'bypass forced updates',
  'bypass forced update',
  'block forced updates',
  'block update prompts',
  'block update prompt',
  'disable auto update',
  'disable auto updates',
  'disable auto-update',
  'disable auto-updates',
  'disable update check',
  'disable update checks',
  'disable update prompts',
  'disable update prompt',
  'hide update prompt',
  'stop remote updates',
  'bypass vpn detection',
  'bypass license verification',
  'bypass okhttp pinning',
  'trust user certificates',
  'override certificate pinning',
  'disable sentry telemetry',
  'disable firebase(google) analytics',
  'deactivate firebase analytics',
  'deactivate firebase performance monitoring',
  'disable analytics',
  'disable analytics & ad tracking',
  'disable crash reporters',
  'disable telemetry',
  'block ads, trackers, and analytics',
  'always enable copy',
  'spoof client',
  'disable dynamic app icon',
  'widevine l3 fallback',
  'spoof wifi connection',
  'disable splash screen',
  'skip splash screen',
  'apk junk cleanup',
  'png optimizer',
  'remove debug info',
  'remove duplicate graphics',
  'remove languages',
  'strip translations',
  'export all activities',
  'allow background activity',
  'keep screen on',
  'force resizable activity',
  'immersive fullscreen',
  'transparent system bars',
  'unlock rotation',
  'allow cleartext traffic',
  'allow mixed content',
  'ensure internet permission',
  'ensure notification permission',
  'ensure storage permissions',
  'unlock revenuecat',
  'revenuecat',
]);

function determinePatchScope(patchName, patchObj) {
  if (patchObj?.isUniversal === true || patchObj?.scope === 'universal') return 'universal';
  if (patchObj?.isUniversal === false && patchObj?.scope === 'app') return 'app';
  if (Array.isArray(patchObj?.targets) && patchObj.targets.length === 0) return 'universal';
  if (Array.isArray(patchObj?.compatiblePackages) && patchObj.compatiblePackages.length === 0) return 'universal';

  const norm = (patchName || '').toLowerCase().trim();
  if (!norm) return 'app';
  if (KNOWN_UNIVERSAL_PATCH_NAMES.has(norm)) return 'universal';

  // Pattern matching heuristics for universal patches
  if (
    norm.startsWith('clone') ||
    norm.startsWith('change package name') ||
    norm.startsWith('spoof ') ||
    norm.includes('installer source') ||
    norm.includes('install source') ||
    norm.includes('installer check') ||
    norm.includes('play store update') ||
    norm.includes('play update') ||
    norm.includes('pairip') ||
    norm.includes('microg') ||
    norm.includes('gmscore') ||
    norm.includes('screenshot') ||
    norm.includes('license verification') ||
    norm.includes('root check') ||
    norm.includes('debuggable') ||
    norm.includes('debugging') ||
    norm.includes('user certificate') ||
    norm.includes('certificate pinning') ||
    norm.includes('revenuecat')
  ) {
    return 'universal';
  }
  return 'app';
}

function getPatchOptionDefinitions(patch) {
  const result = [];
  const existingValues = (patch.options && typeof patch.options === 'object' && !Array.isArray(patch.options))
    ? patch.options
    : {};

  if (Array.isArray(patch.schemaOptions)) {
    patch.schemaOptions.forEach(opt => {
      const key = opt.key || opt.name;
      if (!key) return;
      const val = (existingValues[key] !== undefined) ? existingValues[key] : (opt.default ?? opt.value ?? '');
      const known = PATCH_KNOWN_OPTIONS[key];
      let choices = opt.possibleValues || opt.values || known?.choices || null;
      let type = known?.type || (choices ? 'select' : (typeof val === 'boolean' || opt.type === 'Boolean' ? 'boolean' : (typeof val === 'number' || opt.type === 'Int' ? 'number' : 'string')));
      result.push({
        key,
        label: opt.title || known?.label || key,
        description: opt.description || known?.description || '',
        type,
        value: val,
        choices
      });
    });
  }

  for (const [key, val] of Object.entries(existingValues)) {
    if (result.some(r => r.key === key)) continue;
    const known = PATCH_KNOWN_OPTIONS[key];
    let type = 'string';
    let choices = known?.choices || null;
    if (typeof val === 'boolean') {
      type = 'boolean';
    } else if (typeof val === 'number') {
      type = 'number';
    } else if (known?.type === 'select' || choices) {
      type = 'select';
    }
    result.push({
      key,
      label: known?.label || key,
      description: known?.description || '',
      type,
      value: val,
      choices
    });
  }

  return result;
}

function renderPatchSubOptions(patch, owner, isWizard) {
  const optDefs = getPatchOptionDefinitions(patch);
  if (optDefs.length === 0) return '';

  const rows = optDefs.map(def => {
    let controlHtml = '';
    const updateFn = isWizard ? 'updateWizardPatchOption' : 'updateEditPatchOption';
    const escapedKey = escapeHtml(def.key);
    const escapedOwner = escapeHtml(owner);
    const escapedPatch = escapeHtml(patch.name);

    if (def.type === 'select' && Array.isArray(def.choices)) {
      const optsHtml = def.choices.map(c => {
        const val = typeof c === 'string' ? c : c.value;
        const lbl = typeof c === 'string' ? c : (c.label || c.value);
        const isSel = String(def.value) === String(val);
        return `<option value="${escapeHtml(val)}" ${isSel ? 'selected' : ''}>${escapeHtml(lbl)}</option>`;
      }).join('');
      controlHtml = `
        <select class="form-control form-control-sm patch-option-input" style="width: auto; min-width: 140px; font-size: 0.8125rem;"
          onchange="${updateFn}('${escapedOwner}', '${escapedPatch}', '${escapedKey}', this.value)">
          ${optsHtml}
        </select>
      `;
    } else if (def.type === 'boolean') {
      const isChecked = def.value === true;
      controlHtml = `
        <label class="switch switch-sm" title="${escapedKey}">
          <input type="checkbox" ${isChecked ? 'checked' : ''}
            onchange="${updateFn}('${escapedOwner}', '${escapedPatch}', '${escapedKey}', this.checked)">
          <span class="switch-slider"></span>
        </label>
      `;
    } else if (def.type === 'number') {
      controlHtml = `
        <input type="number" class="form-control form-control-sm patch-option-input" style="width: 100px; font-size: 0.8125rem;"
          value="${escapeHtml(String(def.value ?? ''))}"
          onchange="${updateFn}('${escapedOwner}', '${escapedPatch}', '${escapedKey}', Number(this.value))">
      `;
    } else {
      controlHtml = `
        <input type="text" class="form-control form-control-sm patch-option-input" style="width: 160px; font-size: 0.8125rem;"
          value="${escapeHtml(String(def.value ?? ''))}" placeholder="(Default)"
          onchange="${updateFn}('${escapedOwner}', '${escapedPatch}', '${escapedKey}', this.value)">
      `;
    }

    return `
      <div class="patch-option-row">
        <div class="patch-option-label-wrap">
          <span class="patch-option-key">${escapedKey}</span>
          ${def.description ? `<span class="patch-option-desc">${escapeHtml(def.description)}</span>` : ''}
        </div>
        <div class="patch-option-control">
          ${controlHtml}
        </div>
      </div>
    `;
  }).join('');

  return `<div class="patch-card-options">${rows}</div>`;
}

function updateEditPatchOption(owner, patchName, key, value) {
  const repoData = state.editApp.repoPatches[owner];
  if (!repoData) return;
  const p = repoData.patches.find(x => x.name === patchName);
  if (p) {
    if (!p.options || typeof p.options !== 'object' || Array.isArray(p.options)) {
      p.options = {};
    }
    p.options[key] = value;
  }
}

function updateWizardPatchOption(owner, patchName, key, value) {
  const repoData = state.wizardPatches.repoPatches[owner];
  if (!repoData) return;
  const p = repoData.patches.find(x => x.name === patchName);
  if (p) {
    if (!p.options || typeof p.options !== 'object' || Array.isArray(p.options)) {
      p.options = {};
    }
    p.options[key] = value;
  }
}

function renderPatchCardHtml(patch, isWizard) {
  const toggleFn = isWizard ? 'toggleWizardPatch' : 'toggleEditPatch';
  const owner = patch.repoOwner || '';
  const escapedOwner = escapeHtml(owner);
  const escapedName = escapeHtml(patch.name);
  const scope = patch.scope || 'app';
  const isAppScope = scope === 'app';

  return `
    <div class="patch-card ${patch.enabled ? 'active' : ''}">
      <div class="patch-header-row">
        <div class="patch-title">
          <span class="material-symbols-rounded" style="font-size: 18px; color: ${patch.enabled ? 'var(--primary-cyan)' : 'var(--text-dim)'}; flex-shrink: 0;">
            ${patch.enabled ? 'check_circle' : 'radio_button_unchecked'}
          </span>
          <span class="patch-title-text" style="font-weight: 600;">${escapedName}</span>
          ${patch.defaultEnabled ? '<span class="badge badge-info" style="font-size: 0.6875rem;">Default</span>' : ''}
          <span class="patch-scope-chip ${isAppScope ? 'app-specific' : 'universal'}">
            <span class="material-symbols-rounded" style="font-size: 12px;">${isAppScope ? 'category' : 'public'}</span>
            <span>${isAppScope ? 'App-Specific' : 'Universal'}</span>
          </span>
          <span class="patch-repo-badge">
            <span class="material-symbols-rounded" style="font-size: 12px;">source</span>
            <span>${escapedOwner}</span>
          </span>
        </div>
        <label class="switch" title="${patch.enabled ? 'Enabled' : 'Disabled'}" style="flex-shrink: 0;">
          <input type="checkbox" ${patch.enabled ? 'checked' : ''} onchange="${toggleFn}('${escapedOwner}', '${escapedName}', this.checked)">
          <span class="switch-slider"></span>
        </label>
      </div>
      ${patch.description ? `<div class="patch-description">${escapeHtml(patch.description)}</div>` : ''}
      ${renderPatchSubOptions(patch, owner, isWizard)}
    </div>
  `;
}

function getFilteredPatches(isWizard) {
  const appState = isWizard ? state.wizardPatches : state.editApp;
  const owner = appState.selectedRepoOwner || 'all';
  let patches = [];

  if (owner === 'all') {
    Object.values(appState.repoPatches).forEach(repoData => {
      if (Array.isArray(repoData.patches)) {
        patches.push(...repoData.patches);
      }
    });
  } else if (appState.repoPatches[owner]) {
    patches = [...(appState.repoPatches[owner].patches || [])];
  }

  const totalBeforeFilters = patches.length;
  const totalEnabledBeforeFilters = patches.filter(p => p.enabled).length;

  // Search filter
  if (appState.patchSearch) {
    const q = appState.patchSearch.toLowerCase();
    patches = patches.filter(p =>
      p.name.toLowerCase().includes(q) ||
      (p.description && p.description.toLowerCase().includes(q)) ||
      (p.repoOwner && p.repoOwner.toLowerCase().includes(q)) ||
      (p.options && typeof p.options === 'object' && Object.keys(p.options).some(k => k.toLowerCase().includes(q)))
    );
  }

  // Status filter
  if (appState.patchFilter === 'enabled') {
    patches = patches.filter(p => p.enabled);
  } else if (appState.patchFilter === 'disabled') {
    patches = patches.filter(p => !p.enabled);
  }

  // Scope filter
  if (appState.scopeFilter === 'app') {
    patches = patches.filter(p => (p.scope || 'app') === 'app');
  } else if (appState.scopeFilter === 'universal') {
    patches = patches.filter(p => p.scope === 'universal');
  }

  return {
    patches,
    totalCount: totalBeforeFilters,
    enabledCount: totalEnabledBeforeFilters,
  };
}

function readAliasRowsFromDom(container, includeIncomplete = false) {
  if (!container) return [];
  const aliases = [];
  container.querySelectorAll('.alias-mapping-row').forEach(row => {
    const name = (row.querySelector('.alias-name')?.value || '').trim();
    const selectedPatches = [];
    const customByOwner = {};
    row.querySelectorAll('.alias-repo-col').forEach(col => {
      const owner = col.dataset.owner || '';
      const select = col.querySelector('.alias-repo-select');
      const custom = col.querySelector('.alias-repo-custom');
      let val = select ? select.value : '';
      if (val === '__custom__') {
        val = (custom?.value || '').trim();
        if (val && owner) {
          customByOwner[owner] = val;
        }
      }
      if (val && !selectedPatches.includes(val)) {
        selectedPatches.push(val);
      }
    });

    if (includeIncomplete) {
      const hasCustomDraft = Object.keys(customByOwner).length > 0;
      if (name || selectedPatches.length > 0 || hasCustomDraft) {
        const entry = { name, aliases: selectedPatches };
        if (hasCustomDraft) entry._customByOwner = customByOwner;
        aliases.push(entry);
      }
    } else if (name && selectedPatches.length > 0) {
      aliases.push({ name, aliases: selectedPatches });
    }
  });
  return aliases;
}

function syncAliasDomToState(isWizard) {
  const container = document.getElementById(isWizard ? 'wiz-aliases-list' : 'edit-aliases-list');
  if (!container) return;
  if (!isWizard && (state.editApp?.aliasesLoading || container.querySelector('.alias-loading-placeholder'))) {
    return;
  }
  const items = readAliasRowsFromDom(container, true);
  if (isWizard && state.wizard) {
    state.wizard.aliases = items;
  } else if (!isWizard && state.editApp) {
    state.editApp.aliases = items;
  }
}

function collectAliasData(isWizard) {
  const container = document.getElementById(isWizard ? 'wiz-aliases-list' : 'edit-aliases-list');
  return readAliasRowsFromDom(container, false);
}

function renderAliasRow(isWizard, aliasItem = null) {
  const container = document.getElementById(isWizard ? 'wiz-aliases-list' : 'edit-aliases-list');
  if (!container) return;

  // Remove any placeholder banner before adding an actual alias row
  container.querySelectorAll('.alias-loading-placeholder').forEach(el => el.remove());

  const repoPatches = isWizard ? state.wizardPatches.repoPatches : state.editApp.repoPatches;
  const activeRepos = isWizard
    ? Array.from(state.wizard.repos || [])
    : Array.from(state.editApp.repos || []);

  let owners = activeRepos.map(extractRepoOwner).filter(Boolean);
  owners = [...new Set(owners)];
  if (owners.length === 0) {
    owners = Object.keys(repoPatches || {});
  }
  if (owners.length === 0) {
    owners = ['Repo 1', 'Repo 2'];
  }

  const row = document.createElement('div');
  row.className = 'alias-mapping-row';

  const nameVal = aliasItem?.name || '';
  const customByOwner = (aliasItem && typeof aliasItem._customByOwner === 'object') ? aliasItem._customByOwner : {};
  const hasLoadedRepoPatches = Object.keys(repoPatches || {}).length > 0;
  let repoColsHtml = '';
  const assignedAliases = new Set();

  owners.forEach(owner => {
    const rData = repoPatches?.[owner];
    const patches = rData?.patches || [];
    const explicitCustom = customByOwner[owner] || '';

    let optionsHtml = '<option value="">-- None / Skip --</option>';
    let matchedPatch = '';

    if (!explicitCustom && aliasItem && Array.isArray(aliasItem.aliases)) {
      for (const al of aliasItem.aliases) {
        const normAl = String(al || '').trim().toLowerCase();
        if (!normAl) continue;
        const found = patches.find(p => p.name.trim().toLowerCase() === normAl);
        if (found) {
          matchedPatch = found.name;
          assignedAliases.add(al);
          break;
        }
      }
    }

    // Show enabled patches plus any disabled patch that is already mapped in this alias
    const visiblePatches = patches.filter(p => p.enabled || (matchedPatch && p.name === matchedPatch));

    if (visiblePatches.length === 0) {
      optionsHtml += '<option value="" disabled>(No enabled patches)</option>';
    } else {
      visiblePatches.forEach(p => {
        const isSel = (p.name === matchedPatch);
        const label = p.enabled ? p.name : `${p.name} (disabled)`;
        optionsHtml += `<option value="${escapeHtml(p.name)}" ${isSel ? 'selected' : ''}>${escapeHtml(label)}</option>`;
      });
    }

    optionsHtml += `<option value="__custom__">-- Custom / Unlisted --</option>`;

    repoColsHtml += `
      <div class="alias-repo-col" data-owner="${escapeHtml(owner)}">
        <label class="alias-col-label" title="[${escapeHtml(owner)}] Patch">[${escapeHtml(owner)}] PATCH</label>
        <select class="form-control alias-repo-select" style="font-size: 0.8125rem;">
          ${optionsHtml}
        </select>
        <input type="text" class="form-control alias-repo-custom hidden" style="font-size: 0.8125rem; margin-top: 4px;" placeholder="Type custom patch name...">
      </div>
    `;
  });

  row.innerHTML = `
    <div class="alias-row-header">
      <div class="alias-name-col">
        <label class="alias-col-label">ALIAS NAME</label>
        <input type="text" class="form-control alias-name" placeholder="e.g. Unlock Premium" value="${escapeHtml(nameVal)}" style="font-size: 0.8125rem;">
      </div>
      <div class="alias-remove-col">
        <button class="btn btn-danger btn-sm btn-icon-only" type="button" title="Remove alias"><span class="material-symbols-rounded">close</span></button>
      </div>
    </div>
    <div class="alias-repos-grid">
      ${repoColsHtml}
    </div>
  `;

  // Restore explicit per-owner custom inputs first
  row.querySelectorAll('.alias-repo-col').forEach(col => {
    const owner = col.dataset.owner || '';
    const customVal = customByOwner[owner];
    if (customVal) {
      const sel = col.querySelector('.alias-repo-select');
      const custom = col.querySelector('.alias-repo-custom');
      if (sel && custom) {
        sel.value = '__custom__';
        custom.classList.remove('hidden');
        custom.value = customVal;
        assignedAliases.add(customVal);
      }
    }
  });

  // Preserve leftover unmatched aliases from config.yaml only after patches have loaded
  if (hasLoadedRepoPatches && aliasItem && Array.isArray(aliasItem.aliases)) {
    const unassigned = aliasItem.aliases.filter(al => !assignedAliases.has(al));
    if (unassigned.length > 0) {
      const cols = row.querySelectorAll('.alias-repo-col');
      cols.forEach(col => {
        const sel = col.querySelector('.alias-repo-select');
        const custom = col.querySelector('.alias-repo-custom');
        if (sel && sel.value === '' && unassigned.length > 0) {
          const nextVal = unassigned.shift();
          sel.value = '__custom__';
          custom.classList.remove('hidden');
          custom.value = nextVal;
        }
      });
    }
  }

  // Attach event handlers & sync edits back to state
  row.querySelector('.alias-name')?.addEventListener('input', () => {
    syncAliasDomToState(isWizard);
    if (isWizard) generateYamlPreview();
  });

  row.querySelectorAll('.alias-repo-col').forEach(col => {
    const sel = col.querySelector('.alias-repo-select');
    const custom = col.querySelector('.alias-repo-custom');
    if (!sel || !custom) return;

    sel.addEventListener('change', (e) => {
      if (e.target.value === '__custom__') {
        custom.classList.remove('hidden');
        custom.focus();
      } else {
        custom.classList.add('hidden');
        custom.value = '';
      }
      syncAliasDomToState(isWizard);
      if (isWizard) generateYamlPreview();
    });

    custom.addEventListener('input', () => {
      syncAliasDomToState(isWizard);
      if (isWizard) generateYamlPreview();
    });
  });

  row.querySelector('.btn-danger')?.addEventListener('click', () => {
    row.remove();
    syncAliasDomToState(isWizard);
    if (isWizard) generateYamlPreview();
  });

  container.appendChild(row);
}

function formatErrorMessage(errData, fallbackStatus = 500) {
  if (!errData) return `Server returned status ${fallbackStatus}`;
  if (typeof errData === 'string') return errData;
  if (typeof errData.detail === 'string') return errData.detail;
  if (Array.isArray(errData.detail)) {
    return errData.detail.map(d => (d.msg ? `${d.loc ? d.loc.join('.') + ': ' : ''}${d.msg}` : JSON.stringify(d))).join('; ');
  }
  if (errData.detail && typeof errData.detail === 'object') {
    return errData.detail.message || JSON.stringify(errData.detail);
  }
  if (errData.error) return typeof errData.error === 'string' ? errData.error : JSON.stringify(errData.error);
  if (errData.message) return errData.message;
  return JSON.stringify(errData);
}

function openPatchFetchModal(pkg) {
  const modal = document.getElementById('modal-patch-fetch');
  if (!modal) return;
  const pkgEl = document.getElementById('patch-fetch-modal-pkg');
  if (pkgEl) pkgEl.textContent = pkg;

  // Reset steps
  updatePatchFetchStep('cache', 'Checking...', 'badge-info');
  updatePatchFetchStep('bundle', 'Waiting', 'badge-neutral');
  updatePatchFetchStep('network', 'Waiting', 'badge-neutral');

  // Reset status card
  const spinner = document.getElementById('patch-fetch-spinner');
  if (spinner) spinner.innerHTML = `<span class="material-symbols-rounded" style="font-size: 28px; color: var(--primary-cyan); animation: spin 1s infinite linear;">sync</span>`;

  const titleEl = document.getElementById('patch-fetch-status-title');
  if (titleEl) titleEl.textContent = 'Discovering Patch Options...';

  const subEl = document.getElementById('patch-fetch-status-subtitle');
  if (subEl) subEl.textContent = `Connecting to server and checking repositories for ${pkg}...`;

  const retryBtn = document.getElementById('btn-patch-fetch-retry');
  if (retryBtn) retryBtn.style.display = 'none';

  const footerSummary = document.getElementById('patch-fetch-footer-summary');
  if (footerSummary) footerSummary.textContent = 'Working...';

  clearPatchFetchLogs();
  modal.classList.add('open');
}

function closePatchFetchModal() {
  document.getElementById('modal-patch-fetch')?.classList.remove('open');
}

function updatePatchFetchStep(stepName, text, badgeClass) {
  const badge = document.getElementById(`step-tier-${stepName}-badge`);
  if (!badge) return;
  badge.className = `badge ${badgeClass}`;
  badge.textContent = text;
}

function appendPatchFetchLog(message, type = 'info') {
  const consoleEl = document.getElementById('patch-fetch-log-console');
  if (!consoleEl) return;
  const line = document.createElement('div');
  line.className = 'terminal-line';
  if (type === 'error') line.style.color = '#f87171';
  else if (type === 'success') line.style.color = '#34d399';
  else if (type === 'warning') line.style.color = '#fbbf24';
  else line.style.color = '#e2e8f0';

  line.textContent = message;
  consoleEl.appendChild(line);
  consoleEl.scrollTop = consoleEl.scrollHeight;
}

function clearPatchFetchLogs() {
  const consoleEl = document.getElementById('patch-fetch-log-console');
  if (consoleEl) consoleEl.innerHTML = '';
}

function copyPatchFetchLogs() {
  const consoleEl = document.getElementById('patch-fetch-log-console');
  if (!consoleEl) return;
  copyToClipboard(consoleEl.textContent || '', 'Execution log copied to clipboard', 'Failed to copy log', 'info');
}

async function handleSeeAvailablePatches(isWizard, force = false) {
  const pkg = isWizard ? state.wizard.selectedPackage : state.editApp.package;
  if (!pkg) {
    showToast('Please select a package first.', 'warning');
    return;
  }

  state.lastPatchFetchContext = { isWizard, pkg };

  const activeRepos = isWizard
    ? Array.from(state.wizard.repos || [])
    : Array.from(state.editApp.repos || []);

  if (activeRepos.length === 0) {
    showToast('Please select at least one repository first.', 'warning');
    return;
  }

  // Open the centered verbose progress & log modal
  openPatchFetchModal(pkg);
  appendPatchFetchLog(`[Init] Target Package: ${pkg}`);
  appendPatchFetchLog(`[Init] Checking ${activeRepos.length} repository source(s): ${activeRepos.map(cleanRepoSlug).join(', ')}`);
  if (force) appendPatchFetchLog(`[Init] Force mode enabled: bypassing cached options files`);

  const btn = document.getElementById(isWizard ? 'btn-wiz-download-options' : 'btn-edit-download-options');
  const originalHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> <span>Checking options...</span>`;
  }

  try {
    const res = await fetch(`/api/options-fetch/${encodeURIComponent(pkg)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repos: activeRepos, force: force })
    });

    let data;
    try {
      data = await res.json();
    } catch (parseErr) {
      throw new Error(`Invalid response from server (HTTP ${res.status})`);
    }

    if (!res.ok) {
      const errMsg = formatErrorMessage(data, res.status);
      throw new Error(errMsg);
    }

    // Append server logs to the log console
    if (Array.isArray(data.logs)) {
      data.logs.forEach(line => {
        const lineType = line.includes('Error') ? 'error' : (line.includes('Success') || line.includes('Created') ? 'success' : (line.includes('Warning') ? 'warning' : 'info'));
        appendPatchFetchLog(line, lineType);
      });
    }

    // Update status badges based on repo_statuses
    const statuses = data.repo_statuses || {};
    let hasExisting = false;
    let hasGenerated = false;
    let hasNotFound = false;

    Object.values(statuses).forEach(s => {
      if (s.source === 'options_file') hasExisting = true;
      if (s.source === 'cached_mpp' || s.source === 'downloaded_mpp') hasGenerated = true;
      if (s.source === 'catalog_fallback') hasGenerated = true;
      if (s.status === 'not_found') hasNotFound = true;
    });

    updatePatchFetchStep('cache', hasExisting ? 'Found' : 'Checked', hasExisting ? 'badge-success' : 'badge-neutral');
    updatePatchFetchStep('bundle', hasGenerated ? 'Success' : 'Checked', hasGenerated ? 'badge-success' : 'badge-neutral');
    updatePatchFetchStep('network', hasNotFound ? 'Partial' : (hasGenerated ? 'Loaded' : 'Checked'), hasNotFound ? 'badge-warning' : 'badge-success');

    // Reload patches views with the newly saved or existing server options
    if (isWizard) {
      await loadWizardPatches();
    } else {
      await loadEditAppPatches();
      renderEditRulesTab(); // refresh alias dropdowns with fresh patches
    }

    const totalPatches = data.total_patches ?? 0;
    const isSuccess = data.success !== false && (totalPatches > 0 || hasExisting || hasGenerated);

    const spinner = document.getElementById('patch-fetch-spinner');
    const titleEl = document.getElementById('patch-fetch-status-title');
    const subEl = document.getElementById('patch-fetch-status-subtitle');
    const retryBtn = document.getElementById('btn-patch-fetch-retry');
    const footerSummary = document.getElementById('patch-fetch-footer-summary');

    if (isSuccess) {
      if (spinner) spinner.innerHTML = `<span class="material-symbols-rounded" style="font-size: 28px; color: var(--color-success);">check_circle</span>`;
      if (titleEl) titleEl.textContent = 'Patches Loaded Successfully!';
      if (subEl) subEl.textContent = `Discovered ${totalPatches} available patches across repositories for ${pkg}.`;
      if (footerSummary) footerSummary.textContent = `${totalPatches} patches ready to configure`;
      if (retryBtn) retryBtn.style.display = 'inline-flex';
      showToast(`Loaded ${totalPatches} available patches for ${pkg}!`, 'success');
    } else {
      if (spinner) spinner.innerHTML = `<span class="material-symbols-rounded" style="font-size: 28px; color: var(--color-warning);">warning</span>`;
      if (titleEl) titleEl.textContent = 'No Patches Generated';
      const errNote = data.error || 'No matching patch options could be found in the configured repositories.';
      if (subEl) subEl.textContent = errNote;
      if (footerSummary) footerSummary.textContent = '0 patches found';
      if (retryBtn) retryBtn.style.display = 'inline-flex';
      appendPatchFetchLog(`[Result] Warning: ${errNote}`, 'warning');
      showToast(`No patches found for ${pkg}`, 'warning');
    }

  } catch (err) {
    const errorMsg = formatErrorMessage(err);
    console.error('Error fetching/downloading options to server:', err);
    appendPatchFetchLog(`[Fatal Error] ${errorMsg}`, 'error');

    const spinner = document.getElementById('patch-fetch-spinner');
    if (spinner) spinner.innerHTML = `<span class="material-symbols-rounded" style="font-size: 28px; color: var(--color-danger);">error</span>`;

    const titleEl = document.getElementById('patch-fetch-status-title');
    if (titleEl) titleEl.textContent = 'Failed to Fetch Patches';

    const subEl = document.getElementById('patch-fetch-status-subtitle');
    if (subEl) subEl.textContent = errorMsg;

    const retryBtn = document.getElementById('btn-patch-fetch-retry');
    if (retryBtn) retryBtn.style.display = 'inline-flex';

    const footerSummary = document.getElementById('patch-fetch-footer-summary');
    if (footerSummary) footerSummary.textContent = 'Error during discovery';

    showToast(`Error loading patches: ${errorMsg}`, 'error');
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = originalHtml;
    }
  }
}


// ---------------------------------------------------------------------------
// Wizard Step 3: Configure Patches
// ---------------------------------------------------------------------------
async function loadWizardPatches() {
  const pkg = state.wizard.selectedPackage;
  const pkgLabel = document.getElementById('wiz-patches-pkg-label');
  if (pkgLabel) pkgLabel.textContent = pkg;

  const listEl = document.getElementById('wiz-patches-list');
  if (listEl) {
    listEl.innerHTML = `<div style="text-align: center; padding: 28px; color: var(--text-dim);"><span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> Loading patch catalog...</div>`;
  }

  const activeRepos = Array.from(state.wizard.repos || []);
  if (activeRepos.length === 0) {
    state.wizardPatches.repoPatches = {};
    const repoSelect = document.getElementById('wiz-patch-repo-filter');
    if (repoSelect) {
      repoSelect.innerHTML = `<option value="all">All Repositories (0)</option>`;
      state.wizardPatches.selectedRepoOwner = 'all';
      repoSelect.value = 'all';
    }
    renderWizardPatchesList();
    return;
  }

  let [existingOptions, catalog] = await Promise.all([
    fetchAppOptions(pkg),
    fetchMorpheCatalog()
  ]);

  // Only trigger backend CLI/download options-fetch if a repo is missing matching channel options AND (for latest) catalog patch definitions
  const wizChannels = state.wizard.repoChannels || {};
  const missingRepos = activeRepos.filter(repoUrl => {
    const owner = extractRepoOwner(repoUrl);
    const desiredChannel = wizChannels[repoUrl] === 'pre-release' ? 'pre-release' : 'latest';
    const loadedFile = existingOptions.files?.[owner];
    const hasOptions = Boolean(loadedFile && (!loadedFile.channel || loadedFile.channel === desiredChannel));
    const hasCatalogPatches = desiredChannel === 'latest' && Boolean(catalog?.[pkg]?.patches_by_repo?.[repoUrl]?.length > 0);
    return !hasOptions && !hasCatalogPatches;
  });

  if (missingRepos.length > 0) {
    const missingNames = missingRepos.map(cleanRepoSlug).join(', ');
    updateWizardLoadingModal(
      'Downloading & Populating Patches...',
      `Downloading release bundle & populating patches for ${missingNames} via Morphe CLI...`
    );
    try {
      const fetchRes = await fetch(`/api/options-fetch/${encodeURIComponent(pkg)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repos: missingRepos, repo_channels: wizChannels, force: false })
      });
      if (fetchRes.ok) {
        const fetchedData = await fetchRes.json();
        existingOptions.files = { ...(existingOptions.files || {}), ...(fetchedData.files || {}) };
      }
    } catch (e) {
      console.warn('Auto options-fetch failed, proceeding with catalog fallback:', e);
    }
  }

  state.wizardPatches.repoPatches = {};

  activeRepos.forEach(repoUrl => {
    const owner = extractRepoOwner(repoUrl);
    const desiredChannel = wizChannels[repoUrl] === 'pre-release' ? 'pre-release' : 'latest';
    const loadedFile = existingOptions.files?.[owner];
    const savedPatches = (loadedFile && (!loadedFile.channel || loadedFile.channel === desiredChannel)) ? (loadedFile.patches || {}) : {};
    const catPatches = desiredChannel === 'latest' ? (catalog?.[pkg]?.patches_by_repo?.[repoUrl] || []) : [];

    const patchList = [];
    const seenNames = new Set();

    catPatches.forEach(cp => {
      seenNames.add(cp.name);
      const scope = determinePatchScope(cp.name, cp);
      const isUniv = scope === 'universal' || cp.isUniversal === true;
      const isDefault = isUniv ? false : Boolean(cp.default === true || cp.use === true);
      const saved = savedPatches[cp.name];
      const isEnabled = (saved !== undefined && saved.enabled !== undefined) ? (saved.enabled === true) : isDefault;

      let initialOptions = {};
      if (Array.isArray(cp.options)) {
        cp.options.forEach(opt => {
          if (opt.key) initialOptions[opt.key] = opt.default ?? opt.value ?? '';
        });
      } else if (cp.options && typeof cp.options === 'object' && !Array.isArray(cp.options)) {
        initialOptions = JSON.parse(JSON.stringify(cp.options));
      }
      if (saved?.options && typeof saved.options === 'object' && !Array.isArray(saved.options)) {
        Object.assign(initialOptions, JSON.parse(JSON.stringify(saved.options)));
      }
      if (Object.keys(initialOptions).length === 0) {
        initialOptions = null;
      }

      patchList.push({
        name: cp.name,
        description: cp.description,
        enabled: isEnabled,
        defaultEnabled: isDefault,
        options: initialOptions,
        schemaOptions: Array.isArray(cp.options) ? cp.options : null,
        repoOwner: owner,
        repoUrl: repoUrl,
        scope: determinePatchScope(cp.name, cp),
      });
    });

    for (const [sName, sData] of Object.entries(savedPatches)) {
      if (!seenNames.has(sName)) {
        seenNames.add(sName);
        const isEnabled = (sData.enabled === true);
        patchList.push({
          name: sName,
          description: '(Saved patch)',
          enabled: isEnabled,
          defaultEnabled: false,
          options: (sData.options && typeof sData.options === 'object') ? JSON.parse(JSON.stringify(sData.options)) : null,
          schemaOptions: null,
          repoOwner: owner,
          repoUrl: repoUrl,
          scope: determinePatchScope(sName, sData),
        });
      }
    }

    state.wizardPatches.repoPatches[owner] = {
      repoUrl: repoUrl,
      owner: owner,
      channel: desiredChannel,
      patches: patchList
    };
  });

  const owners = Object.keys(state.wizardPatches.repoPatches);
  const repoSelect = document.getElementById('wiz-patch-repo-filter');
  if (repoSelect) {
    repoSelect.innerHTML = `<option value="all">All Repositories (${owners.length})</option>` +
      owners.map(o => {
        const r = state.wizardPatches.repoPatches[o];
        return `<option value="${o}">${o} (${cleanRepoSlug(r.repoUrl)})</option>`;
      }).join('');
    if (!state.wizardPatches.selectedRepoOwner || (state.wizardPatches.selectedRepoOwner !== 'all' && !owners.includes(state.wizardPatches.selectedRepoOwner))) {
      state.wizardPatches.selectedRepoOwner = 'all';
    }
    repoSelect.value = state.wizardPatches.selectedRepoOwner;
  }

  renderWizardPatchesList();
}

function renderWizardPatchesList() {
  const container = document.getElementById('wiz-patches-list');
  if (!container) return;

  const { patches, totalCount, enabledCount } = getFilteredPatches(true);

  if (totalCount === 0) {
    const hasRepos = (state.wizard?.repos?.size || 0) > 0;
    container.innerHTML = hasRepos
      ? `
      <div style="text-align: center; padding: 28px; background: var(--bg-surface-elevated); border-radius: var(--radius-md); border: 1px dashed var(--border-subtle);">
        <span class="material-symbols-rounded" style="font-size: 36px; color: var(--text-dim);">tune</span>
        <div style="font-weight: 600; margin-top: 8px;">No Patches Loaded Yet</div>
        <p style="color: var(--text-muted); font-size: 0.8125rem; margin-top: 4px;">
          Check server options or fetch them directly from the repository.
        </p>
        <button type="button" class="btn btn-primary btn-sm" style="margin-top: 12px;" onclick="handleSeeAvailablePatches(true)">
          <span class="material-symbols-rounded">visibility</span>
          <span>See Available Patches</span>
        </button>
      </div>
    `
      : `
      <div style="text-align: center; padding: 28px; background: var(--bg-surface-elevated); border-radius: var(--radius-md); border: 1px dashed var(--border-subtle);">
        <span class="material-symbols-rounded" style="font-size: 36px; color: var(--text-dim);">source</span>
        <div style="font-weight: 600; margin-top: 8px;">No Repositories Selected</div>
        <p style="color: var(--text-muted); font-size: 0.8125rem; margin-top: 4px;">
          Go back and select or add at least one repository to view available patches.
        </p>
      </div>
    `;
    updateWizardPatchCounts(0, 0);
    return;
  }

  if (patches.length === 0) {
    container.innerHTML = `<p style="padding: 24px; text-align: center; color: var(--text-muted);">No patches match your filter.</p>`;
    updateWizardPatchCounts(enabledCount, totalCount);
    return;
  }

  container.innerHTML = patches.map(patch => renderPatchCardHtml(patch, true)).join('');
  updateWizardPatchCounts(enabledCount, totalCount);
}

function updateWizardPatchCounts(enabled, total) {
  const countLabel = document.getElementById('wiz-patches-count-label');
  const repoLabel = document.getElementById('wiz-patches-repo-label');
  const owner = state.wizardPatches.selectedRepoOwner || 'all';
  if (countLabel) countLabel.textContent = `${enabled} of ${total} patches enabled`;
  if (repoLabel) repoLabel.textContent = owner === 'all' ? '[All Repositories]' : `[${owner}]`;
}

function toggleWizardPatch(owner, patchName, isChecked) {
  const repoData = state.wizardPatches.repoPatches[owner];
  if (!repoData) return;
  const p = repoData.patches.find(x => x.name === patchName);
  if (p) {
    p.enabled = isChecked;
    const { totalCount, enabledCount } = getFilteredPatches(true);
    updateWizardPatchCounts(enabledCount, totalCount);
  }
}

function setWizardPatchesDefault() {
  const owner = state.wizardPatches.selectedRepoOwner || 'all';
  const targets = (owner === 'all')
    ? Object.values(state.wizardPatches.repoPatches)
    : [state.wizardPatches.repoPatches[owner]].filter(Boolean);

  targets.forEach(rd => {
    (rd.patches || []).forEach(p => {
      p.enabled = p.defaultEnabled;
    });
  });
  renderWizardPatchesList();
  showToast('Restored official default patch selections', 'info');
}

function setWizardPatchesAll(enabled) {
  const owner = state.wizardPatches.selectedRepoOwner || 'all';
  const targets = (owner === 'all')
    ? Object.values(state.wizardPatches.repoPatches)
    : [state.wizardPatches.repoPatches[owner]].filter(Boolean);

  targets.forEach(rd => {
    (rd.patches || []).forEach(p => {
      p.enabled = enabled;
    });
  });
  renderWizardPatchesList();
}

// ---------------------------------------------------------------------------
// Application Configuration & Patch Editor Modal
// ---------------------------------------------------------------------------
async function openEditAppModal(pkg) {
  if (!morpheCatalogData) {
    try {
      await fetchMorpheCatalog();
    } catch (e) {
      console.warn('Could not fetch morphe catalog:', e);
    }
  }

  const app = state.configuredApps.find(a => (a.package || a.package_name) === pkg) || { package: pkg };
  const catalogItem = (morpheCatalogData && morpheCatalogData[pkg]) ? morpheCatalogData[pkg] : null;
  const friendlyName = catalogItem?.name || getFallbackAppName(pkg);
  const iconUrl = catalogItem?.icon_url;

  const titleEl = document.getElementById('edit-app-title');
  const pkgEl = document.getElementById('edit-app-pkg');
  const avatarEl = document.getElementById('edit-app-avatar');

  if (titleEl) titleEl.textContent = `Configure ${friendlyName}`;
  if (pkgEl) pkgEl.textContent = pkg;
  if (avatarEl) {
    avatarEl.innerHTML = iconUrl
      ? `<img src="${iconUrl}" style="width: 100%; height: 100%; object-fit: cover;" onerror="this.onerror=null; this.parentElement.innerHTML='<span class=\\'material-symbols-rounded\\'>android</span>'">`
      : `<span class="material-symbols-rounded">android</span>`;
  }

  const appRepos = app.repos || [];
  const activeReposSet = new Set(appRepos);
  const appRepoChannels = { ...(app.repo_channels || {}) };
  appRepos.forEach(r => {
    if (!appRepoChannels[r]) appRepoChannels[r] = 'latest';
  });

  const sysArch = state.systemArch || 'arm64-v8a';
  const currentArch = app.override_arch || app.architecture || sysArch;
  const isCustomArch = Boolean(app.override_arch && app.override_arch !== sysArch);

  const editArchSel = document.getElementById('edit-app-arch');
  const editArchBadge = document.getElementById('edit-arch-badge');
  if (editArchSel) editArchSel.value = currentArch;
  if (editArchBadge) {
    if (isCustomArch) {
      editArchBadge.className = 'badge badge-info';
      editArchBadge.textContent = 'Custom';
    } else {
      editArchBadge.className = 'badge';
      editArchBadge.textContent = 'System Default';
    }
  }

  // Always clear stale alias rows from any previously opened app before initializing
  const aliasContainer = document.getElementById('edit-aliases-list');
  if (aliasContainer) aliasContainer.innerHTML = '';

  state.editApp = {
    package: pkg,
    appName: friendlyName,
    iconUrl: iconUrl,
    repos: activeReposSet,
    repoChannels: { ...appRepoChannels },
    initialRepos: new Set(appRepos),
    initialRepoChannels: { ...appRepoChannels },
    initialAliases: JSON.stringify(app.patch_aliases || []),
    aliases: JSON.parse(JSON.stringify(app.patch_aliases || [])),
    aliasesLoading: true,
    aliasesHydrated: false,
    initialArch: currentArch,
    activeTab: 'repos',
    repoPatches: {},
    selectedRepoOwner: 'all',
    patchFilter: 'all',
    scopeFilter: 'all',
    patchSearch: '',
    patchesLoadPromise: null,
    patchesLoadKey: null,
    patchesLoadSeq: 0,
  };

  const currentEditState = state.editApp;

  switchEditTab('repos');
  renderEditReposTab();
  renderEditRulesTab();

  document.getElementById('modal-edit-app')?.classList.add('open');

  // Pre-load patches in background for Tab 2 & Aliases in Tab 3
  try {
    await loadEditAppPatches();
  } catch (e) {
    console.error('Error loading patches for edit modal:', e);
  } finally {
    if (state.editApp === currentEditState) {
      currentEditState.aliasesLoading = false;
      currentEditState.aliasesHydrated = true;
      renderEditRulesTab();
    }
  }
}

function closeEditAppModal() {
  if (state.editApp) {
    state.editApp.patchesLoadSeq = (state.editApp.patchesLoadSeq || 0) + 1;
    state.editApp.patchesLoadPromise = null;
    state.editApp.patchesLoadKey = null;
    state.editApp.aliasesLoading = false;
    state.editApp.aliasesHydrated = false;
  }
  const aliasContainer = document.getElementById('edit-aliases-list');
  if (aliasContainer) aliasContainer.innerHTML = '';
  document.getElementById('modal-edit-app')?.classList.remove('open');
}

function ensureEditPatchesLoaded() {
  const currentActiveRepos = Array.from(state.editApp.repos || []);
  if (currentActiveRepos.length === 0) {
    return loadEditAppPatches();
  }
  const currentOwners = currentActiveRepos.map(extractRepoOwner);
  const existingLoadedOwners = Object.keys(state.editApp.repoPatches);
  const editChannels = state.editApp.repoChannels || {};
  const desiredKey = currentActiveRepos
    .slice()
    .sort()
    .map(r => `${r}::${editChannels[r] === 'pre-release' ? 'pre-release' : 'latest'}`)
    .join('|');

  if (state.editApp.patchesLoadPromise && state.editApp.patchesLoadKey === desiredKey) {
    return state.editApp.patchesLoadPromise;
  }

  const needsReload = currentActiveRepos.some(r => {
    const o = extractRepoOwner(r);
    const loaded = state.editApp.repoPatches[o];
    const desiredCh = editChannels[r] === 'pre-release' ? 'pre-release' : 'latest';
    return !loaded || (loaded.channel && loaded.channel !== desiredCh);
  }) || existingLoadedOwners.some(o => !currentOwners.includes(o));

  if (needsReload || existingLoadedOwners.length === 0) {
    return loadEditAppPatches();
  }
  return null;
}

function switchEditTab(tabName) {
  if (state.editApp?.activeTab === 'rules' && tabName !== 'rules') {
    if (!state.editApp.aliasesLoading && state.editApp.aliasesHydrated) {
      syncAliasDomToState(false);
    }
  }
  state.editApp.activeTab = tabName;

  document.querySelectorAll('#modal-edit-app .modal-tab-item').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.editTab === tabName);
  });

  document.getElementById('edit-tab-content-repos')?.classList.toggle('hidden', tabName !== 'repos');
  document.getElementById('edit-tab-content-patches')?.classList.toggle('hidden', tabName !== 'patches');
  document.getElementById('edit-tab-content-rules')?.classList.toggle('hidden', tabName !== 'rules');

  if (tabName === 'patches') {
    const pending = ensureEditPatchesLoaded();
    if (!pending) {
      renderEditPatchesList();
    }
  } else if (tabName === 'rules') {
    const pending = ensureEditPatchesLoaded();
    if (pending) {
      state.editApp.aliasesLoading = true;
      state.editApp.aliasesHydrated = false;
      renderEditRulesTab();
      const editRef = state.editApp;
      pending.finally(() => {
        if (state.editApp === editRef) {
          editRef.aliasesLoading = false;
          editRef.aliasesHydrated = true;
          renderEditRulesTab();
        }
      });
    } else {
      renderEditRulesTab();
    }
  }
}

function renderEditReposTab() {
  const pkg = state.editApp.package;
  const list = document.getElementById('edit-suggested-repos-list');
  if (!list) return;

  list.innerHTML = '';

  const catalogItem = (morpheCatalogData && morpheCatalogData[pkg]) ? morpheCatalogData[pkg] : null;
  const suggested = (catalogItem?.repo_details && catalogItem.repo_details.length > 0)
    ? [...catalogItem.repo_details]
    : [];

  // Guarantee official Morphe repo is suggested for all Morphe default apps
  if (typeof MORPHE_DEFAULT_APPS !== 'undefined' && Object.keys(MORPHE_DEFAULT_APPS).includes(pkg)) {
    if (!suggested.some(r => r.repo_url === MORPHE_OFFICIAL_REPO_URL)) {
      suggested.unshift({
        repo_url: MORPHE_OFFICIAL_REPO_URL,
        name: 'Morphe',
        source: 'github',
        patch_count: MORPHE_DEFAULT_APPS[pkg]?.patch_count || 'Default',
      });
    }
  }
  const addedUrls = new Set();
  const suggestedInputs = [];
  const globalInputs = [];

  // Update master toolbar count badges
  const suggestedCountBadge = document.getElementById('edit-suggested-count-badge');
  if (suggestedCountBadge) suggestedCountBadge.textContent = suggested.length;

  // 1. Recommended Repositories Section
  const suggestedSection = document.createElement('div');
  suggestedSection.style.marginBottom = '14px';

  const suggestedHeader = document.createElement('div');
  suggestedHeader.style.cssText = 'display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;';
  suggestedHeader.innerHTML = `
    <div style="font-size: 0.8125rem; font-weight: 700; color: var(--text-dim); text-transform: uppercase;">Recommended Repositories (${suggested.length})</div>
  `;
  suggestedSection.appendChild(suggestedHeader);

  const suggestedWrap = document.createElement('div');
  suggestedWrap.style.cssText = 'display: flex; flex-direction: column; gap: 8px;';

  if (suggested.length > 0) {
    suggested.forEach(r => {
      addedUrls.add(r.repo_url);
      const isChecked = state.editApp.repos.has(r.repo_url);
      const el = createEditRepoCheckboxElement(r.repo_url, cleanRepoSlug(r.repo_url), r.patch_count ? `${r.patch_count} patches` : 'Compatible', isChecked, () => {
        updateEditMasterCheckboxes();
      });
      suggestedInputs.push(el.querySelector('.repo-select-checkbox'));
      suggestedWrap.appendChild(el);
    });
  } else {
    const emptyNote = document.createElement('p');
    emptyNote.style.cssText = 'color: var(--text-muted); font-size: 0.8125rem; margin-bottom: 4px;';
    emptyNote.textContent = 'No package-specific suggested repos in Morphe catalog for this app.';
    suggestedWrap.appendChild(emptyNote);
  }
  suggestedSection.appendChild(suggestedWrap);
  list.appendChild(suggestedSection);

  // 2. Other Available Repositories Section
  const globalSection = document.createElement('div');
  globalSection.style.marginBottom = '14px';

  const globalEligible = state.globalRepos.filter(gUrl => !addedUrls.has(gUrl));
  const globalCountBadge = document.getElementById('edit-global-count-badge');
  if (globalCountBadge) globalCountBadge.textContent = globalEligible.length;

  const globalHeader = document.createElement('div');
  globalHeader.style.cssText = 'display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px;';
  globalHeader.innerHTML = `
    <div style="font-size: 0.8125rem; font-weight: 700; color: var(--text-dim); text-transform: uppercase;">Other Available Repositories (${globalEligible.length})</div>
  `;
  globalSection.appendChild(globalHeader);

  const globalWrap = document.createElement('div');
  globalWrap.style.cssText = 'display: flex; flex-direction: column; gap: 8px;';

  globalEligible.forEach(gUrl => {
    addedUrls.add(gUrl);
    const isChecked = state.editApp.repos.has(gUrl);
    const item = createEditRepoCheckboxElement(gUrl, cleanRepoSlug(gUrl), 'Repository', isChecked, () => {
      updateEditMasterCheckboxes();
    });
    globalInputs.push(item.querySelector('.repo-select-checkbox'));
    globalWrap.appendChild(item);
  });
  globalSection.appendChild(globalWrap);
  list.appendChild(globalSection);

  // 3. Custom repos already in repos
  const customSection = document.createElement('div');
  const customWrap = document.createElement('div');
  customWrap.style.cssText = 'display: flex; flex-direction: column; gap: 8px;';
  let hasCustom = false;

  state.editApp.repos.forEach(rUrl => {
    if (!addedUrls.has(rUrl)) {
      hasCustom = true;
      addedUrls.add(rUrl);
      const item = createEditRepoCheckboxElement(rUrl, cleanRepoSlug(rUrl), 'Custom', true, () => {
        updateEditMasterCheckboxes();
      });
      customWrap.appendChild(item);
    }
  });

  if (hasCustom) {
    customSection.innerHTML = `<div style="font-size: 0.8125rem; font-weight: 700; color: var(--text-dim); text-transform: uppercase; margin-bottom: 8px;">Custom Repositories</div>`;
    customSection.appendChild(customWrap);
    list.appendChild(customSection);
  }

  function updateEditMasterCheckboxes() {
    const masterSuggested = document.getElementById('edit-toggle-all-suggested');
    if (masterSuggested) {
      if (suggestedInputs.length === 0) {
        masterSuggested.checked = false;
        masterSuggested.disabled = true;
        masterSuggested.indeterminate = false;
      } else {
        masterSuggested.disabled = false;
        const checkedCount = suggestedInputs.filter(i => i.checked).length;
        masterSuggested.checked = checkedCount === suggestedInputs.length;
        masterSuggested.indeterminate = checkedCount > 0 && checkedCount < suggestedInputs.length;
      }
    }

    const masterGlobal = document.getElementById('edit-toggle-all-global');
    if (masterGlobal) {
      if (globalInputs.length === 0) {
        masterGlobal.checked = false;
        masterGlobal.disabled = true;
        masterGlobal.indeterminate = false;
      } else {
        masterGlobal.disabled = false;
        const checkedCount = globalInputs.filter(i => i.checked).length;
        masterGlobal.checked = checkedCount === globalInputs.length;
        masterGlobal.indeterminate = checkedCount > 0 && checkedCount < globalInputs.length;
      }
    }
  }

  updateEditMasterCheckboxes();

  const masterSuggested = document.getElementById('edit-toggle-all-suggested');
  if (masterSuggested) {
    masterSuggested.onchange = (e) => {
      const isChecked = e.target.checked;
      suggested.forEach(r => {
        if (isChecked) state.editApp.repos.add(r.repo_url);
        else state.editApp.repos.delete(r.repo_url);
      });
      suggestedInputs.forEach(i => { i.checked = isChecked; });
      updateEditMasterCheckboxes();
    };
  }

  const masterGlobal = document.getElementById('edit-toggle-all-global');
  if (masterGlobal) {
    masterGlobal.onchange = (e) => {
      const isChecked = e.target.checked;
      globalEligible.forEach(gUrl => {
        if (isChecked) state.editApp.repos.add(gUrl);
        else state.editApp.repos.delete(gUrl);
      });
      globalInputs.forEach(i => { i.checked = isChecked; });
      updateEditMasterCheckboxes();
    };
  }
}

function addEditSuggestedRepoItem(repo, isChecked = true) {
  const list = document.getElementById('edit-suggested-repos-list');
  if (!list) return;
  const slug = cleanRepoSlug(repo.repo_url);
  const el = createEditRepoCheckboxElement(repo.repo_url, slug, repo.patch_count || 'Custom', isChecked);
  list.appendChild(el);
  if (isChecked) {
    state.editApp.repos.add(repo.repo_url);
  }
}

function createEditRepoCheckboxElement(url, label, badgeText, isChecked = false, onToggleChange = null) {
  return buildRepoRowElement(state.editApp, url, label, badgeText, isChecked, onToggleChange);
}


function renderEditRulesTab() {
  const aliasContainer = document.getElementById('edit-aliases-list');
  if (!aliasContainer) return;

  aliasContainer.innerHTML = '';

  if (state.editApp?.aliasesLoading) {
    aliasContainer.innerHTML = `<div class="alias-loading-placeholder" style="font-size: 0.8125rem; color: var(--text-dim); padding: 10px 12px; background: var(--bg-surface-elevated); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); display: flex; align-items: center; gap: 8px;"><span class="material-symbols-rounded" style="font-size: 16px; animation: spin 1s linear infinite;">sync</span><span>Loading repository patches for alias mapping...</span></div>`;
    return;
  }

  const itemsToRender = Array.isArray(state.editApp?.aliases) ? state.editApp.aliases : [];
  itemsToRender.forEach(item => {
    renderAliasRow(false, item);
  });
}

function addEditAliasRow(aliasItem = null) {
  if (state.editApp) {
    state.editApp.aliasesLoading = false;
    state.editApp.aliasesHydrated = true;
  }
  renderAliasRow(false, aliasItem);
  syncAliasDomToState(false);
}

async function loadEditAppPatches() {
  if (!state.editApp) return;
  const editState = state.editApp;
  const pkg = editState.package;
  const listEl = document.getElementById('edit-patches-list');

  const activeRepos = Array.from(editState.repos || []);
  const editChannels = editState.repoChannels || {};
  const loadKey = activeRepos
    .slice()
    .sort()
    .map(r => `${r}::${editChannels[r] === 'pre-release' ? 'pre-release' : 'latest'}`)
    .join('|');

  if (activeRepos.length === 0) {
    editState.patchesLoadSeq = (editState.patchesLoadSeq || 0) + 1;
    editState.patchesLoadPromise = null;
    editState.patchesLoadKey = null;
    editState.repoPatches = {};
    const select = document.getElementById('edit-patch-repo-filter');
    if (select) {
      select.innerHTML = `<option value="all">All Repositories (0)</option>`;
      editState.selectedRepoOwner = 'all';
      select.value = 'all';
    }
    renderEditPatchesList();
    return;
  }

  if (editState.patchesLoadPromise && editState.patchesLoadKey === loadKey) {
    return editState.patchesLoadPromise;
  }

  if (listEl) {
    listEl.innerHTML = `<div style="text-align: center; padding: 28px; color: var(--text-dim);"><span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> Loading options and patch catalog...</div>`;
  }

  const seq = (editState.patchesLoadSeq || 0) + 1;
  editState.patchesLoadSeq = seq;
  editState.patchesLoadKey = loadKey;

  const isCurrentRun = () => Boolean(state.editApp && state.editApp === editState && state.editApp.patchesLoadSeq === seq);

  const loadPromise = (async () => {
    try {
      let [existingOptions, catalog] = await Promise.all([
        fetchAppOptions(pkg),
        fetchMorpheCatalog()
      ]);
      if (!isCurrentRun()) return;

      // Only trigger backend CLI/download options-fetch if a repo is missing matching channel options AND (for latest) catalog patch definitions
      const missingRepos = activeRepos.filter(repoUrl => {
        const owner = extractRepoOwner(repoUrl);
        const desiredChannel = editChannels[repoUrl] === 'pre-release' ? 'pre-release' : 'latest';
        const loadedFile = existingOptions.files?.[owner];
        const hasOptions = Boolean(loadedFile && (!loadedFile.channel || loadedFile.channel === desiredChannel));
        const hasCatalogPatches = desiredChannel === 'latest' && Boolean(catalog?.[pkg]?.patches_by_repo?.[repoUrl]?.length > 0);
        return !hasOptions && !hasCatalogPatches;
      });

      if (missingRepos.length > 0) {
        try {
          const fetchRes = await fetch(`/api/options-fetch/${encodeURIComponent(pkg)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ repos: missingRepos, repo_channels: editChannels, force: false })
          });
          if (fetchRes.ok) {
            const fetchedData = await fetchRes.json();
            existingOptions.files = { ...(existingOptions.files || {}), ...(fetchedData.files || {}) };
          }
        } catch (e) {
          console.warn('Auto options-fetch in edit modal failed:', e);
        }
        if (!isCurrentRun()) return;
      }

      editState.repoPatches = {};

      activeRepos.forEach(repoUrl => {
        const owner = extractRepoOwner(repoUrl);
        const desiredChannel = editChannels[repoUrl] === 'pre-release' ? 'pre-release' : 'latest';
        const loadedFile = existingOptions.files?.[owner];
        const savedPatches = (loadedFile && (!loadedFile.channel || loadedFile.channel === desiredChannel)) ? (loadedFile.patches || {}) : {};
        const catPatches = desiredChannel === 'latest' ? (catalog?.[pkg]?.patches_by_repo?.[repoUrl] || []) : [];

        const patchList = [];
        const seenNames = new Set();

        catPatches.forEach(cp => {
          seenNames.add(cp.name);
          const scope = determinePatchScope(cp.name, cp);
          const isUniv = scope === 'universal' || cp.isUniversal === true;
          const isDefault = isUniv ? false : Boolean(cp.default === true || cp.use === true);
          const saved = savedPatches[cp.name];
          const isEnabled = (saved !== undefined && saved.enabled !== undefined) ? (saved.enabled === true) : isDefault;

          let initialOptions = {};
          if (Array.isArray(cp.options)) {
            cp.options.forEach(opt => {
              if (opt.key) initialOptions[opt.key] = opt.default ?? opt.value ?? '';
            });
          } else if (cp.options && typeof cp.options === 'object' && !Array.isArray(cp.options)) {
            initialOptions = JSON.parse(JSON.stringify(cp.options));
          }
          if (saved?.options && typeof saved.options === 'object' && !Array.isArray(saved.options)) {
            Object.assign(initialOptions, JSON.parse(JSON.stringify(saved.options)));
          }
          if (Object.keys(initialOptions).length === 0) {
            initialOptions = null;
          }

          patchList.push({
            name: cp.name,
            description: cp.description,
            enabled: isEnabled,
            defaultEnabled: isDefault,
            options: initialOptions,
            schemaOptions: Array.isArray(cp.options) ? cp.options : null,
            repoOwner: owner,
            repoUrl: repoUrl,
            scope: determinePatchScope(cp.name, cp),
          });
        });

        for (const [sName, sData] of Object.entries(savedPatches)) {
          if (!seenNames.has(sName)) {
            seenNames.add(sName);
            const isEnabled = (sData.enabled === true);
            patchList.push({
              name: sName,
              description: '(Saved patch)',
              enabled: isEnabled,
              defaultEnabled: false,
              options: (sData.options && typeof sData.options === 'object') ? JSON.parse(JSON.stringify(sData.options)) : null,
              schemaOptions: null,
              repoOwner: owner,
              repoUrl: repoUrl,
              scope: determinePatchScope(sName, sData),
            });
          }
        }

        editState.repoPatches[owner] = {
          repoUrl: repoUrl,
          owner: owner,
          channel: desiredChannel,
          patches: patchList
        };
      });

      const owners = Object.keys(editState.repoPatches);
      const select = document.getElementById('edit-patch-repo-filter');
      if (select) {
        select.innerHTML = `<option value="all">All Repositories (${owners.length})</option>` +
          owners.map(o => {
            const r = editState.repoPatches[o];
            return `<option value="${o}">${o} (${cleanRepoSlug(r.repoUrl)})</option>`;
          }).join('');

        if (!editState.selectedRepoOwner || (editState.selectedRepoOwner !== 'all' && !owners.includes(editState.selectedRepoOwner))) {
          editState.selectedRepoOwner = 'all';
        }
        select.value = editState.selectedRepoOwner;
      }

      renderEditPatchesList();
    } finally {
      if (state.editApp === editState && editState.patchesLoadSeq === seq) {
        editState.patchesLoadPromise = null;
        editState.patchesLoadKey = null;
      }
    }
  })();

  editState.patchesLoadPromise = loadPromise;
  return loadPromise;
}

function renderEditPatchesList() {
  const container = document.getElementById('edit-patches-list');
  if (!container) return;

  const { patches, totalCount, enabledCount } = getFilteredPatches(false);

  if (totalCount === 0) {
    const hasRepos = (state.editApp?.repos?.size || 0) > 0;
    container.innerHTML = hasRepos
      ? `
      <div style="text-align: center; padding: 28px; background: var(--bg-surface-elevated); border-radius: var(--radius-md); border: 1px dashed var(--border-subtle);">
        <span class="material-symbols-rounded" style="font-size: 36px; color: var(--text-dim);">tune</span>
        <div style="font-weight: 600; margin-top: 8px;">No Patches Loaded Yet</div>
        <p style="color: var(--text-muted); font-size: 0.8125rem; margin-top: 4px;">
          Check server options or fetch them directly from the repository.
        </p>
        <button type="button" class="btn btn-primary btn-sm" style="margin-top: 12px;" onclick="handleSeeAvailablePatches(false)">
          <span class="material-symbols-rounded">visibility</span>
          <span>See Available Patches</span>
        </button>
      </div>
    `
      : `
      <div style="text-align: center; padding: 28px; background: var(--bg-surface-elevated); border-radius: var(--radius-md); border: 1px dashed var(--border-subtle);">
        <span class="material-symbols-rounded" style="font-size: 36px; color: var(--text-dim);">source</span>
        <div style="font-weight: 600; margin-top: 8px;">No Repositories Selected</div>
        <p style="color: var(--text-muted); font-size: 0.8125rem; margin-top: 4px;">
          Select or add at least one repository in the Repositories tab to view available patches.
        </p>
      </div>
    `;
    updateEditPatchCounts(0, 0);
    return;
  }

  if (patches.length === 0) {
    container.innerHTML = `<p style="padding: 24px; text-align: center; color: var(--text-muted);">No patches match your filter.</p>`;
    updateEditPatchCounts(enabledCount, totalCount);
    return;
  }

  container.innerHTML = patches.map(patch => renderPatchCardHtml(patch, false)).join('');
  updateEditPatchCounts(enabledCount, totalCount);
}

function updateEditPatchCounts(enabled, total) {
  const countLabel = document.getElementById('edit-patch-count-label');
  const owner = state.editApp.selectedRepoOwner || 'all';
  if (countLabel) {
    const scopeSuffix = state.editApp.scopeFilter !== 'all' ? ` (${state.editApp.scopeFilter})` : '';
    const repoPrefix = owner !== 'all' ? `[${owner}] ` : '';
    countLabel.textContent = `${repoPrefix}${enabled} of ${total} patches enabled${scopeSuffix}`;
  }
}

function toggleEditPatch(owner, patchName, isChecked) {
  const repoData = state.editApp.repoPatches[owner];
  if (!repoData) return;
  const p = repoData.patches.find(x => x.name === patchName);
  if (p) {
    p.enabled = isChecked;
    const { totalCount, enabledCount } = getFilteredPatches(false);
    updateEditPatchCounts(enabledCount, totalCount);
  }
}

function setEditPatchesDefault() {
  const owner = state.editApp.selectedRepoOwner || 'all';
  const targets = (owner === 'all')
    ? Object.values(state.editApp.repoPatches)
    : [state.editApp.repoPatches[owner]].filter(Boolean);

  targets.forEach(rd => {
    (rd.patches || []).forEach(p => {
      p.enabled = p.defaultEnabled;
    });
  });
  renderEditPatchesList();
  showToast('Restored official default patch selections', 'info');
}

function setEditPatchesAll(enabled) {
  const owner = state.editApp.selectedRepoOwner || 'all';
  const targets = (owner === 'all')
    ? Object.values(state.editApp.repoPatches)
    : [state.editApp.repoPatches[owner]].filter(Boolean);

  targets.forEach(rd => {
    (rd.patches || []).forEach(p => {
      p.enabled = enabled;
    });
  });
  renderEditPatchesList();
}

async function saveEditAppModal() {
  const pkg = state.editApp.package;
  const btnSave = document.getElementById('btn-edit-save');
  if (btnSave) {
    btnSave.disabled = true;
    btnSave.innerHTML = `<span class="material-symbols-rounded" style="animation: spin 1s infinite linear;">sync</span> <span>Saving...</span>`;
  }

  try {
    // 1. Save options files for each loaded repo owner
    let savedOptionsCount = 0;
    for (const [owner, repoData] of Object.entries(state.editApp.repoPatches)) {
      if (!repoData.patches || repoData.patches.length === 0) continue;
      const patchesPayload = {};
      repoData.patches.forEach(p => {
        patchesPayload[p.name] = {
          enabled: p.enabled,
          ...(p.options ? { options: p.options } : {})
        };
      });

      const optRes = await fetch(`/api/options/${encodeURIComponent(pkg)}/${encodeURIComponent(owner)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          channel: repoData.channel || 'latest',
          meta: { package: pkg, repo: repoData.repoUrl, channel: repoData.channel || 'latest' },
          patches: patchesPayload
        })
      });
      if (optRes.ok) savedOptionsCount++;
    }

    // 2. Only update config.yaml if Repositories, Channels, Aliases, or Architecture were modified
    const aliases = state.editApp.aliasesHydrated
      ? collectAliasData(false)
      : (state.editApp.aliases || []).filter(a => a && a.name && Array.isArray(a.aliases) && a.aliases.length > 0).map(a => ({ name: a.name, aliases: a.aliases }));
    const finalRepoUrls = Array.from(state.editApp.repos || []);
    const initialRepoUrls = Array.from(state.editApp.initialRepos || []);
    const finalChannels = state.editApp.repoChannels || {};
    const initialChannels = state.editApp.initialRepoChannels || {};
    const initialAliasesStr = state.editApp.initialAliases || '[]';
    const currentAliasesStr = JSON.stringify(aliases);

    const sysArch = state.systemArch || 'arm64-v8a';
    const selectedArch = document.getElementById('edit-app-arch')?.value || state.editApp.initialArch || sysArch;
    const archChanged = selectedArch !== (state.editApp.initialArch || sysArch);

    const reposChanged = finalRepoUrls.length !== initialRepoUrls.length ||
      !finalRepoUrls.every(r => initialRepoUrls.includes(r));
    const channelsChanged = finalRepoUrls.some(r => (finalChannels[r] || 'latest') !== (initialChannels[r] || 'latest'));
    const aliasesChanged = currentAliasesStr !== initialAliasesStr;

    let configUpdated = false;
    if (reposChanged || channelsChanged || aliasesChanged || archChanged) {
      const finalRepos = finalRepoUrls.map(u => ({ url: u, 'pre-release': finalChannels[u] === 'pre-release' }));
      const payload = {
        package: pkg,
        repos: finalRepos,
        repo_channels: finalChannels,
        patch_aliases: aliases,
        override_arch: selectedArch,
      };

      const cfgRes = await fetch('/api/config/app', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (!cfgRes.ok) {
        const err = await cfgRes.json();
        throw new Error(err.detail || 'Failed to update app config');
      }
      configUpdated = true;
    }

    const toastMsg = configUpdated
      ? `Saved configuration & patch options for ${state.editApp.appName}!`
      : `Saved patch options for ${state.editApp.appName}!`;

    showToast(toastMsg, 'success');
    closeEditAppModal();
    loadConfig();
    loadStatus();
  } catch (err) {
    showToast(`Error saving: ${err.message}`, 'error');
  } finally {
    if (btnSave) {
      btnSave.disabled = false;
      btnSave.innerHTML = `<span class="material-symbols-rounded">save</span> <span>Save Changes</span>`;
    }
  }
}

// ---------------------------------------------------------------------------
// Toast Notification Utility
// ---------------------------------------------------------------------------
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.style.cssText = `
    background: var(--bg-surface-elevated);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-md);
    padding: 12px 18px;
    box-shadow: var(--shadow-lg);
    font-size: 0.875rem;
    font-weight: 500;
    color: var(--text-main);
    display: flex;
    align-items: center;
    gap: 10px;
    animation: toast-in 0.2s ease;
  `;

  let icon = 'info';
  let color = 'var(--primary-cyan)';
  if (type === 'success') { icon = 'check_circle'; color = 'var(--color-success)'; }
  if (type === 'error') { icon = 'error'; color = 'var(--color-danger)'; }
  if (type === 'warning') { icon = 'warning'; color = 'var(--color-warning)'; }

  toast.innerHTML = `
    <span class="material-symbols-rounded" style="color: ${color}; font-size: 18px;">${icon}</span>
    <span>${escapeHtml(message)}</span>
  `;

  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(8px)';
    toast.style.transition = 'all 0.2s ease';
    setTimeout(() => toast.remove(), 200);
  }, 3500);
}

function escapeHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// ---------------------------------------------------------------------------
// Clipboard Copy Utility (Secure Context + Plain HTTP Fallback)
// ---------------------------------------------------------------------------
function legacyCopyToClipboard(text) {
  const previouslyFocused = document.activeElement;
  const host = document.querySelector('.modal-backdrop.open') || document.body;
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.setAttribute('readonly', '');
  textarea.setAttribute('aria-hidden', 'true');
  textarea.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;outline:none;opacity:0;pointer-events:none;';

  host.appendChild(textarea);
  let copied = false;
  try {
    textarea.focus({ preventScroll: true });
    textarea.select();
    textarea.setSelectionRange(0, text.length);
    copied = document.execCommand('copy');
  } catch (_) {
    copied = false;
  } finally {
    textarea.remove();
    if (previouslyFocused && typeof previouslyFocused.focus === 'function') {
      try {
        previouslyFocused.focus({ preventScroll: true });
      } catch (_) {}
    }
  }
  return copied;
}

async function writeTextToClipboard(text) {
  const value = String(text ?? '');
  if (window.isSecureContext && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(value);
      return true;
    } catch (_) {
      // Fall through to execCommand fallback if Clipboard API permission is denied
    }
  }
  return legacyCopyToClipboard(value);
}

async function copyToClipboard(text, successMessage, errorMessage = 'Failed to copy to clipboard', toastType = 'success') {
  const ok = await writeTextToClipboard(text);
  if (ok) {
    if (successMessage) showToast(successMessage, toastType);
  } else {
    showToast(errorMessage, 'error');
  }
  return ok;
}

// ---------------------------------------------------------------------------
// Hash Routing & Deep Linking (#/files, #/files/<pkg>)
// ---------------------------------------------------------------------------
function handleHashRouting() {
  const hash = window.location.hash || '';
  if (hash.startsWith('#files') || hash.startsWith('#/files')) {
    const sub = hash.replace(/^#\/?files\/?/, '');
    switchTab('files', decodeURIComponent(sub));
  } else if (hash === '#obtainium' || hash === '#/obtainium' || hash === '#sync' || hash === '#/sync') {
    openObtainiumModal();
  } else if (!hash && state.activeTab === 'files') {
    switchTab('apps');
  }
}

// ---------------------------------------------------------------------------
// Patched APK File Browser & Result Viewer Logic
// ---------------------------------------------------------------------------
function navigateToPackageFiles(pkg) {
  switchTab('files', pkg);
}

async function loadFiles(subpath = '') {
  state.currentFilesPath = subpath;
  const tbody = document.getElementById('files-table-body');
  const breadcrumbsEl = document.getElementById('files-breadcrumbs');
  const countsEl = document.getElementById('files-stat-counts');
  const sizeEl = document.getElementById('files-stat-size');

  if (tbody) {
    tbody.innerHTML = `
      <tr>
        <td colspan="5" style="text-align: center; padding: 48px; color: var(--text-dim);">
          <span class="material-symbols-rounded" style="font-size: 28px; animation: spin 1s infinite linear;">sync</span>
          <div style="margin-top: 8px;">Loading directory contents...</div>
        </td>
      </tr>
    `;
  }

  // Update hash without page reload
  const cleanPath = subpath.replace(/^\/+|\/+$/g, '');
  const targetHash = cleanPath ? `#/files/${cleanPath}` : '#/files';
  if (window.location.hash !== targetHash) {
    history.replaceState(null, '', targetHash);
  }

  try {
    const res = await fetch(`/api/files?path=${encodeURIComponent(subpath)}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const data = await res.json();
    state.cachedFilesData = data;

    // Render Breadcrumbs
    if (breadcrumbsEl) {
      breadcrumbsEl.innerHTML = data.breadcrumbs.map((crumb, idx) => {
        const isLast = idx === data.breadcrumbs.length - 1;
        if (isLast) {
          return `<span style="font-weight: 600; color: var(--primary-cyan);">${escapeHtml(crumb.name)}</span>`;
        }
        return `
          <button type="button" class="btn-link" onclick="loadFiles('${escapeHtml(crumb.path)}')" style="background: none; border: none; padding: 0; color: var(--text-muted); cursor: pointer; font-family: inherit; font-size: inherit; text-decoration: underline;">
            ${escapeHtml(crumb.name)}
          </button>
          <span style="color: var(--text-dim);">/</span>
        `;
      }).join('');
    }

    // Render Rows
    if (tbody) {
      let rowsHtml = '';

      // Parent Directory row
      if (data.parent_path !== null) {
        rowsHtml += `
          <tr class="file-table-row" style="border-bottom: 1px solid var(--border-subtle); cursor: pointer;" onclick="loadFiles('${escapeHtml(data.parent_path)}')">
            <td style="padding: 10px 16px; width: 36px; text-align: center;">
              <span class="material-symbols-rounded" style="color: var(--primary-cyan); font-size: 20px; vertical-align: middle;">arrow_upward</span>
            </td>
            <td style="padding: 10px 16px; font-weight: 600; color: var(--text-main);">
              .. Parent Directory
            </td>
            <td style="padding: 10px 16px; color: var(--text-dim); font-size: 0.8125rem;">Directory</td>
            <td class="col-mtime" style="padding: 10px 16px; color: var(--text-dim); font-size: 0.8125rem;">-</td>
            <td style="padding: 10px 16px; text-align: right;">
              <button class="btn btn-secondary btn-sm" type="button" onclick="event.stopPropagation(); loadFiles('${escapeHtml(data.parent_path)}')">
                <span>Up</span>
              </button>
            </td>
          </tr>
        `;
      }

      // Directories
      for (const d of data.dirs) {
        const encodedDirPath = encodeURIComponent(d.path);
        rowsHtml += `
          <tr class="file-table-row" style="border-bottom: 1px solid var(--border-subtle); cursor: pointer;" onclick="loadFiles(decodeURIComponent('${encodedDirPath}'))">
            <td style="padding: 10px 16px; width: 36px; text-align: center;">
              <span class="material-symbols-rounded" style="color: var(--primary-cyan); font-size: 20px; vertical-align: middle;">folder</span>
            </td>
            <td style="padding: 10px 16px;">
              <span class="file-item-name" style="font-weight: 600; color: var(--text-main);">${escapeHtml(d.name)}/</span>
            </td>
            <td style="padding: 10px 16px; color: var(--text-muted); font-size: 0.8125rem;">
              <span class="badge" style="background: rgba(32, 207, 206, 0.1); color: var(--primary-cyan); font-size: 0.75rem;">
                ${d.item_count} ${d.item_count === 1 ? 'item' : 'items'}
              </span>
            </td>
            <td class="col-mtime" style="padding: 10px 16px; color: var(--text-dim); font-size: 0.8125rem; font-family: var(--font-mono);">${escapeHtml(d.mtime)}</td>
            <td style="padding: 10px 16px; text-align: right;">
              <div style="display: inline-flex; gap: 6px; justify-content: flex-end; align-items: center;">
                <button class="btn btn-secondary btn-sm" type="button" onclick="event.stopPropagation(); loadFiles(decodeURIComponent('${encodedDirPath}'))">
                  <span>Open</span>
                  <span class="material-symbols-rounded" style="font-size: 15px;">arrow_forward</span>
                </button>
                <button class="btn btn-danger btn-sm btn-icon-only" type="button" title="Delete directory" aria-label="Delete ${escapeHtml(d.name)}" onclick="event.stopPropagation(); openDeleteFileModal(decodeURIComponent('${encodedDirPath}'))">
                  <span class="material-symbols-rounded" style="font-size: 16px;">delete</span>
                </button>
              </div>
            </td>
          </tr>
        `;
      }

      // Files
      for (const f of data.files) {
        let iconHtml = '<span class="material-symbols-rounded" style="color: var(--text-dim); font-size: 20px; vertical-align: middle;">description</span>';
        let badgeHtml = '';
        let actionButtonsHtml = '';
        const encodedFilePath = encodeURIComponent(f.path);

        if (f.is_apk) {
          iconHtml = '<span class="material-symbols-rounded" style="color: var(--color-success); font-size: 20px; vertical-align: middle;">android</span>';
          badgeHtml = '<span class="badge badge-success" style="font-size: 0.75rem; margin-left: 6px;">APK</span>';
          actionButtonsHtml = `
            <a href="${f.url}" download="${escapeHtml(f.name)}" class="btn btn-primary btn-sm" style="display: inline-flex; align-items: center; gap: 4px;" title="Download patched APK">
              <span class="material-symbols-rounded" style="font-size: 15px;">download</span>
              <span class="file-action-text">Download APK</span>
            </a>
          `;
        } else if (f.is_result_json) {
          iconHtml = '<span class="material-symbols-rounded" style="color: var(--primary-cyan); font-size: 20px; vertical-align: middle;">analytics</span>';
          actionButtonsHtml = `
            <button onclick="viewResultJson('${f.url}', '${escapeHtml(f.name)}', '${escapeHtml(data.current_path)}')" class="btn btn-primary btn-sm" type="button" style="display: inline-flex; align-items: center; gap: 4px;" title="View patch audit results">
              <span class="material-symbols-rounded" style="font-size: 15px;">visibility</span>
              <span class="file-action-text">View</span>
            </button>
            <a href="${f.url}?download=1" download="${escapeHtml(f.name)}" class="btn btn-secondary btn-sm" style="display: inline-flex; align-items: center; gap: 4px;" title="Download raw result.json">
              <span class="material-symbols-rounded" style="font-size: 15px;">download</span>
              <span class="file-action-text">Download</span>
            </a>
          `;
        } else {
          actionButtonsHtml = `
            <a href="${f.url}?download=1" download="${escapeHtml(f.name)}" class="btn btn-secondary btn-sm" style="display: inline-flex; align-items: center; gap: 4px;">
              <span class="material-symbols-rounded" style="font-size: 15px;">download</span>
              <span class="file-action-text">Download</span>
            </a>
          `;
        }

        rowsHtml += `
          <tr class="file-table-row" style="border-bottom: 1px solid var(--border-subtle);">
            <td style="padding: 10px 16px; width: 36px; text-align: center;">
              ${iconHtml}
            </td>
            <td style="padding: 10px 16px;">
              <span class="file-item-name" style="font-weight: 500; color: var(--text-main);">${escapeHtml(f.name)}</span>
              ${badgeHtml}
            </td>
            <td style="padding: 10px 16px; color: var(--text-muted); font-size: 0.8125rem; font-family: var(--font-mono);">${escapeHtml(f.size)}</td>
            <td class="col-mtime" style="padding: 10px 16px; color: var(--text-dim); font-size: 0.8125rem; font-family: var(--font-mono);">${escapeHtml(f.mtime)}</td>
            <td style="padding: 10px 16px; text-align: right;">
              <div style="display: inline-flex; gap: 6px; justify-content: flex-end; align-items: center;">
                ${actionButtonsHtml}
                <button class="btn btn-danger btn-sm btn-icon-only" type="button" title="Delete file" aria-label="Delete ${escapeHtml(f.name)}" onclick="openDeleteFileModal(decodeURIComponent('${encodedFilePath}'))">
                  <span class="material-symbols-rounded" style="font-size: 16px;">delete</span>
                </button>
              </div>
            </td>
          </tr>
        `;
      }

      if (data.dirs.length === 0 && data.files.length === 0 && data.parent_path === null) {
        rowsHtml = `
          <tr>
            <td colspan="5" style="text-align: center; padding: 48px; color: var(--text-dim);">
              <span class="material-symbols-rounded" style="font-size: 32px; color: var(--text-dim);">folder_off</span>
              <p style="margin-top: 8px;">No files or directories found in apps/patched/.</p>
            </td>
          </tr>
        `;
      } else if (data.dirs.length === 0 && data.files.length === 0) {
        rowsHtml += `
          <tr>
            <td colspan="5" style="text-align: center; padding: 32px; color: var(--text-dim);">
              This directory is empty.
            </td>
          </tr>
        `;
      }

      tbody.innerHTML = rowsHtml;
    }

    if (countsEl) {
      countsEl.textContent = `Showing ${data.dirs.length} ${data.dirs.length === 1 ? 'directory' : 'directories'}, ${data.files.length} ${data.files.length === 1 ? 'file' : 'files'}`;
    }
    if (sizeEl) {
      sizeEl.textContent = `Total: ${data.formatted_total_bytes}`;
    }

    // Re-apply filter if user has typed in search box
    filterFilesTable();

  } catch (err) {
    if (tbody) {
      tbody.innerHTML = `
        <tr>
          <td colspan="5" style="text-align: center; padding: 40px; color: var(--color-danger);">
            <span class="material-symbols-rounded" style="font-size: 28px;">error</span>
            <p style="margin-top: 8px;">Failed to load files: ${escapeHtml(err.message)}</p>
            <button class="btn btn-secondary btn-sm" onclick="loadFiles('${escapeHtml(subpath)}')" style="margin-top: 12px;">Retry</button>
          </td>
        </tr>
      `;
    }
    showToast(`Error reading directory: ${err.message}`, 'error');
  }
}

function filterFilesTable() {
  const query = (document.getElementById('files-filter-input')?.value || '').toLowerCase().trim();
  document.querySelectorAll('.file-table-row').forEach(row => {
    const text = row.querySelector('.file-item-name')?.textContent.toLowerCase() || '';
    if (!query || text.includes(query)) {
      row.style.display = '';
    } else {
      row.style.display = 'none';
    }
  });
}

async function viewResultJson(fileUrl, fileName, contextPath) {
  const modal = document.getElementById('modal-result-viewer');
  if (!modal) return;

  // Open modal in loading state
  modal.classList.add('open');
  switchResultModalTab('summary');

  document.getElementById('res-meta-pkg').textContent = 'Loading...';
  document.getElementById('res-meta-ver').textContent = 'Loading...';
  document.getElementById('res-meta-status').innerHTML = '<span class="badge badge-info">Loading</span>';
  document.getElementById('res-modal-badge').className = 'badge badge-info';
  document.getElementById('res-modal-badge').textContent = 'Loading';
  document.getElementById('res-steps-container').innerHTML = '<span style="color: var(--text-dim);">Loading steps...</span>';
  document.getElementById('res-applied-list').innerHTML = '';
  document.getElementById('res-applied-count').textContent = '0';
  document.getElementById('res-failed-list').innerHTML = '';
  document.getElementById('res-failed-count').textContent = '0';
  document.getElementById('res-failed-wrapper').style.display = 'none';
  document.getElementById('res-json-pre').textContent = 'Loading result.json...';

  const fullDisplayPath = contextPath ? `${contextPath}/${fileName}` : fileName;
  const filePathEl = document.getElementById('res-modal-filepath');
  if (filePathEl) {
    filePathEl.textContent = fullDisplayPath;
    filePathEl.title = fullDisplayPath;
  }

  const btnDownload = document.getElementById('btn-res-modal-download');
  if (btnDownload) {
    btnDownload.href = `${fileUrl}?download=1`;
    btnDownload.download = fileName || 'result.json';
  }

  try {
    const res = await fetch(fileUrl);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.currentResultJson = data;

    // Package & Version
    document.getElementById('res-meta-pkg').textContent = data.packageName || '-';
    document.getElementById('res-meta-ver').textContent = data.packageVersion ? `v${data.packageVersion}` : '-';

    // Status Determination
    const isSuccess = data.success !== false && (!data.failedPatches || data.failedPatches.length === 0);
    const hasFailures = data.failedPatches && data.failedPatches.length > 0;
    const hasApplied = data.appliedPatches && data.appliedPatches.length > 0;

    let statusText = 'SUCCESS';
    let statusClass = 'badge-success';
    if (!isSuccess) {
      if (hasApplied && hasFailures) {
        statusText = 'PARTIAL';
        statusClass = 'badge-warning';
      } else {
        statusText = 'FAILED';
        statusClass = 'badge-danger';
      }
    }

    const badgeHeader = document.getElementById('res-modal-badge');
    badgeHeader.className = `badge ${statusClass}`;
    badgeHeader.textContent = statusText;

    document.getElementById('res-meta-status').innerHTML = `
      <span class="badge ${statusClass}">${statusText}</span>
    `;

    // Pipeline Steps
    const steps = data.stepResults || data.patchingSteps || [];
    const stepsContainer = document.getElementById('res-steps-container');
    if (steps.length === 0) {
      stepsContainer.innerHTML = `<span style="color: var(--text-dim); font-size: 0.8125rem;">No explicit steps recorded.</span>`;
    } else {
      stepsContainer.innerHTML = steps.map(s => {
        const stepSuccess = s.success !== false;
        const icon = stepSuccess ? 'check_circle' : 'cancel';
        const color = stepSuccess ? 'var(--color-success)' : 'var(--color-danger)';
        const bg = stepSuccess ? 'rgba(16, 185, 129, 0.1)' : 'rgba(244, 63, 94, 0.1)';
        return `
          <div style="background: ${bg}; border: 1px solid ${color}; border-radius: var(--radius-sm); padding: 6px 12px; display: inline-flex; align-items: center; gap: 6px; font-size: 0.8125rem;">
            <span class="material-symbols-rounded" style="color: ${color}; font-size: 16px;">${icon}</span>
            <span style="font-weight: 600; color: var(--text-main); font-family: var(--font-mono);">${escapeHtml(s.step || 'STEP')}</span>
            ${s.message ? `<span style="font-size: 0.75rem; color: var(--text-dim);">— ${escapeHtml(s.message)}</span>` : ''}
          </div>
        `;
      }).join('');
    }

    // Applied Patches
    const applied = data.appliedPatches || [];
    document.getElementById('res-applied-count').textContent = applied.length;
    const appliedListEl = document.getElementById('res-applied-list');
    if (applied.length === 0) {
      appliedListEl.innerHTML = `<div style="color: var(--text-dim); font-size: 0.8125rem; padding: 8px 0;">No applied patches recorded.</div>`;
    } else {
      appliedListEl.innerHTML = applied.map(p => {
        const pName = typeof p === 'string' ? p : (p.name || 'Unknown Patch');
        const options = (typeof p === 'object' && p.options) ? p.options : null;
        let optsHtml = '';
        if (Array.isArray(options) && options.length > 0) {
          optsHtml = `<div style="margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px;">` +
            options.map(opt => `<span style="background: var(--bg-surface-elevated); border: 1px solid var(--border-subtle); padding: 1px 6px; border-radius: 4px; font-size: 0.6875rem; font-family: var(--font-mono); color: var(--text-muted);">${escapeHtml(opt.key)}: ${escapeHtml(String(opt.value))}</span>`).join('') +
            `</div>`;
        }
        return `
          <div class="drawer-patch-item" style="padding: 8px 12px; background: var(--bg-surface-elevated); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); margin-bottom: 6px;">
            <div style="display: flex; align-items: center; gap: 6px;">
              <span class="material-symbols-rounded" style="font-size: 15px; color: var(--color-success); flex-shrink: 0;">check</span>
              <span style="font-weight: 500; font-size: 0.8125rem; color: var(--text-main);">${escapeHtml(pName)}</span>
            </div>
            ${optsHtml}
          </div>
        `;
      }).join('');
    }

    // Failed Patches
    const failed = data.failedPatches || [];
    document.getElementById('res-failed-count').textContent = failed.length;
    const failedWrapper = document.getElementById('res-failed-wrapper');
    const failedListEl = document.getElementById('res-failed-list');
    if (failed.length > 0) {
      failedWrapper.style.display = 'block';
      failedListEl.innerHTML = failed.map(p => {
        const pName = typeof p === 'object' && p.patch ? (p.patch.name || 'Unknown Patch') : (p.name || 'Unknown Patch');
        const reason = typeof p === 'object' ? (p.reason || p.error || p.message || '') : String(p);
        const err = cleanPatchErrorMessage(reason);
        const stackHtml = err.stack
          ? `<details class="stacktrace-details" style="margin-top: 6px;"><summary style="cursor: pointer; font-size: 0.75rem; color: var(--primary-cyan);">View stack trace ▾</summary><pre class="stacktrace-pre" style="font-family: var(--font-mono); font-size: 0.75rem; max-height: 200px; overflow: auto; padding: 8px; background: rgba(0,0,0,0.3); border-radius: 4px; margin-top: 4px; white-space: pre-wrap;">${escapeHtml(err.stack)}</pre></details>`
          : '';
        return `
          <div class="drawer-patch-item failed" style="padding: 8px 12px; background: rgba(244, 63, 94, 0.08); border: 1px solid rgba(244, 63, 94, 0.25); border-radius: var(--radius-sm); margin-bottom: 6px;">
            <div style="display: flex; align-items: flex-start; gap: 6px;">
              <span class="material-symbols-rounded" style="font-size: 15px; color: var(--color-danger); flex-shrink: 0; margin-top: 2px;">close</span>
              <div style="flex: 1;">
                <span style="font-weight: 600; font-size: 0.8125rem; color: var(--text-main);">${escapeHtml(pName)}</span>
                ${err.summary ? `<div style="font-size: 0.75rem; color: var(--color-danger); margin-top: 2px;">${escapeHtml(err.summary)}</div>` : ''}
                ${stackHtml}
              </div>
            </div>
          </div>
        `;
      }).join('');
    } else {
      failedWrapper.style.display = 'none';
      failedListEl.innerHTML = '';
    }

    // Pretty JSON
    document.getElementById('res-json-pre').textContent = JSON.stringify(data, null, 2);

  } catch (err) {
    document.getElementById('res-json-pre').textContent = `Failed to load ${fileName}: ${err.message}`;
    document.getElementById('res-meta-status').innerHTML = `<span class="badge badge-danger">Error Loading</span>`;
    showToast(`Error reading result.json: ${err.message}`, 'error');
  }
}

function switchResultModalTab(tabName) {
  document.querySelectorAll('#modal-result-viewer .modal-tab-item').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.resTab === tabName);
  });
  document.getElementById('res-tab-content-summary')?.classList.toggle('hidden', tabName !== 'summary');
  document.getElementById('res-tab-content-json')?.classList.toggle('hidden', tabName !== 'json');
}

function closeResultViewerModal() {
  document.getElementById('modal-result-viewer')?.classList.remove('open');
}

// ---------------------------------------------------------------------------
// Obtainium Integration & 1-Click Sync
// ---------------------------------------------------------------------------

let cachedObtainiumExport = null;
let obtainiumRequest = null;

function renderObtainiumQrCode(qrContainer, qrUrl) {
  qrContainer.innerHTML = '';
  if (typeof QRCode === 'undefined') {
    const link = document.createElement('a');
    link.href = qrUrl;
    link.textContent = 'Open Sync Link';
    link.style.color = '#0d0e12';
    qrContainer.append(link);
    return;
  }

  const scratch = document.createElement('div');
  const instance = new QRCode(scratch, {
    text: qrUrl,
    width: 200,
    height: 200,
    colorDark: '#0d0e12',
    colorLight: '#ffffff',
    correctLevel: QRCode.CorrectLevel.M
  });

  const model = instance && instance._oQRCode;
  if (model && typeof model.getModuleCount === 'function' && typeof model.isDark === 'function') {
    const count = model.getModuleCount();
    const paths = [];
    for (let row = 0; row < count; row++) {
      for (let col = 0; col < count; col++) {
        if (model.isDark(row, col)) {
          paths.push(`M${col} ${row}h1v1h-1z`);
        }
      }
    }
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${count} ${count}`);
    svg.setAttribute('width', '200');
    svg.setAttribute('height', '200');
    svg.setAttribute('shape-rendering', 'crispEdges');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'Obtainium sync QR code');
    svg.setAttribute('title', qrUrl);

    const bg = document.createElementNS(svgNS, 'rect');
    bg.setAttribute('width', String(count));
    bg.setAttribute('height', String(count));
    bg.setAttribute('fill', '#ffffff');

    const fg = document.createElementNS(svgNS, 'path');
    fg.setAttribute('d', paths.join(''));
    fg.setAttribute('fill', '#0d0e12');

    svg.appendChild(bg);
    svg.appendChild(fg);
    qrContainer.appendChild(svg);
    return;
  }

  const canvas = scratch.querySelector('canvas');
  if (canvas) {
    canvas.style.display = 'block';
    qrContainer.appendChild(canvas);
  } else {
    const link = document.createElement('a');
    link.href = qrUrl;
    link.textContent = 'Open Sync Link';
    link.style.color = '#0d0e12';
    qrContainer.append(link);
  }
}

async function openObtainiumModal(specificPackage = null) {
  const modal = document.getElementById('modal-obtainium');
  if (!modal) return;

  modal.classList.add('open');

  obtainiumRequest?.abort();
  const request = new AbortController();
  obtainiumRequest = request;

  const mobileBox = document.getElementById('obtainium-mobile-box');
  const directBtn = document.getElementById('btn-obtainium-direct-link');
  const warnEl = document.getElementById('obtainium-localhost-warning');
  const countEl = document.getElementById('obtainium-app-count-text');
  const query = specificPackage ? '?' + new URLSearchParams({ package: specificPackage }) : '';

  document.getElementById('obtainium-bulk-actions').classList.toggle('hidden', Boolean(specificPackage));
  document.getElementById('obtainium-direct-label').textContent = specificPackage
    ? 'Add This App to Obtainium'
    : '1-Tap Add All to Obtainium';
  mobileBox?.classList.add('hidden');
  directBtn?.removeAttribute('href');
  warnEl?.classList.add('hidden');
  if (countEl) countEl.textContent = '';

  // Loading state in QR container
  const qrContainer = document.getElementById('obtainium-qr-container');
  if (qrContainer) {
    qrContainer.innerHTML = '<span class="material-symbols-rounded" style="font-size: 32px; color: #0d0e12; animation: spin 1s infinite linear;">sync</span>';
  }

  cachedObtainiumExport = null;

  try {
    const res = await fetch('/api/obtainium/export' + query, { signal: request.signal });
    if (specificPackage && res.status === 404) {
      throw new Error('No patched release available for this package');
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (request.signal.aborted) return;
    if (!specificPackage) cachedObtainiumExport = data;
    const appsToSync = data.apps || [];

    if (warnEl) {
      const isLocalhost = appsToSync.some(a => (a.url && (a.url.includes('localhost') || a.url.includes('127.0.0.1'))));
      if (isLocalhost) {
        warnEl.classList.remove('hidden');
      } else {
        warnEl.classList.add('hidden');
      }
    }

    // Update count text
    if (countEl) {
      if (specificPackage) {
        countEl.textContent = `Syncs package: ${specificPackage}`;
      } else {
        const count = appsToSync.length;
        countEl.textContent = `Syncs ${count} patched application${count === 1 ? '' : 's'}`;
      }
    }

    // Show direct Obtainium import button on all devices regardless of Android/UA detection
    if (directBtn && appsToSync.length > 0) {
      directBtn.href = `obtainium://apps/${encodeURIComponent(JSON.stringify(appsToSync))}`;
      mobileBox?.classList.remove('hidden');
    }

    // Use the delivery address advertised by the feed so phones can scan from a private dashboard.
    let baseTarget = window.location.origin;
    if (appsToSync[0]?.url) {
      try {
        baseTarget = new URL(appsToSync[0].url, window.location.origin).href;
      } catch (_) {}
    }
    const deliveryUrl = new URL(baseTarget);
    const basePath = deliveryUrl.pathname.replace(/\/+$/, '').replace(/\/repo$/, '');
    deliveryUrl.pathname = `${basePath}/repo/open`;
    deliveryUrl.search = query;
    deliveryUrl.hash = '';
    const qrUrl = deliveryUrl.href;

    if (qrContainer) {
      renderObtainiumQrCode(qrContainer, qrUrl);
    }

  } catch (err) {
    if (request.signal.aborted) return;
    console.error('Failed to load Obtainium export data:', err);
    if (qrContainer) {
      qrContainer.innerHTML = `<div style="color: #991b1b; font-size: 0.8125rem; font-weight: 500; display: flex; align-items: center; justify-content: center; height: 100%; padding: 12px; text-align: center;">${escapeHtml(err.message || 'QR code unavailable')}</div>`;
    }
    showToast('Failed to load Obtainium sync data: ' + err.message, 'error');
  }
}

function closeObtainiumModal() {
  obtainiumRequest?.abort();
  document.getElementById('modal-obtainium')?.classList.remove('open');
}

async function copyObtainiumJson() {
  if (!cachedObtainiumExport) {
    try {
      const res = await fetch('/api/obtainium/export');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      cachedObtainiumExport = data;
      const ok = await writeTextToClipboard(JSON.stringify(data, null, 2));
      if (ok) {
        showToast('Obtainium JSON copied to clipboard!', 'success');
      } else {
        showToast('Obtainium JSON loaded — click Copy JSON Payload again to copy', 'info');
      }
    } catch (err) {
      showToast('Failed to copy: ' + err.message, 'error');
    }
    return;
  }
  await copyToClipboard(
    JSON.stringify(cachedObtainiumExport, null, 2),
    'Obtainium JSON copied to clipboard!',
    'Failed to copy to clipboard'
  );
}

function copyFdroidRepoUrl() {
  let base = '';
  const firstExportUrl = cachedObtainiumExport?.apps?.[0]?.url;
  if (firstExportUrl) {
    try {
      const parsed = new URL(firstExportUrl, window.location.origin);
      base = `${parsed.origin}${parsed.pathname.replace(/\/+$/, '').replace(/\/repo$/, '')}`;
    } catch (_) {}
  }
  if (!base) {
    const customBase = state.settings?.system?.base_url;
    base = (customBase && customBase.trim()) ? customBase.trim().replace(/\/+$/, '').replace(/\/repo$/, '') : window.location.origin;
  }
  const repoUrl = `${base}/repo`;
  copyToClipboard(repoUrl, `F-Droid Repo URL copied: ${repoUrl}`, 'Failed to copy URL');
}

// ---------------------------------------------------------------------------
// Browse APKs File/Directory Deletion Modal
// ---------------------------------------------------------------------------
const deleteFileModalState = {
  path: '',
  isDeleting: false,
  pipelineRunning: false,
  loaded: false,
};

function initDeleteFileModalListeners() {
  const modal = document.getElementById('modal-delete-file');
  document.getElementById('btn-delete-file-close-x')?.addEventListener('click', closeDeleteFileModal);
  document.getElementById('btn-delete-file-cancel')?.addEventListener('click', closeDeleteFileModal);
  document.getElementById('btn-delete-file-confirm')?.addEventListener('click', confirmDeleteFile);
  document.getElementById('btn-delete-file-expand')?.addEventListener('click', toggleDeleteFileList);
  modal?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-delete-file' && !deleteFileModalState.isDeleting) {
      closeDeleteFileModal();
    }
  });
}

function setDeleteFileListExpanded(expanded) {
  const listEl = document.getElementById('delete-file-list');
  const btnEl = document.getElementById('btn-delete-file-expand');
  if (listEl) listEl.classList.toggle('hidden', !expanded);
  if (btnEl) {
    btnEl.classList.toggle('open', expanded);
    btnEl.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    btnEl.title = expanded ? 'Hide files' : 'Show files';
  }
}

function setDeleteFileExpandable(expandable) {
  const btnEl = document.getElementById('btn-delete-file-expand');
  const iconEl = document.getElementById('delete-file-expand-icon');
  if (!btnEl || !iconEl) return;
  btnEl.disabled = !expandable;
  btnEl.style.pointerEvents = expandable ? 'auto' : 'none';
  btnEl.style.cursor = expandable ? 'pointer' : 'default';
  btnEl.style.padding = expandable ? '2px 6px' : '0';
  btnEl.style.marginRight = expandable ? '-6px' : '0';
  iconEl.classList.toggle('hidden', !expandable);
}

function toggleDeleteFileList() {
  const listEl = document.getElementById('delete-file-list');
  const btnEl = document.getElementById('btn-delete-file-expand');
  if (!listEl || !btnEl || btnEl.disabled) return;
  const willExpand = listEl.classList.contains('hidden');
  setDeleteFileListExpanded(willExpand);
}

function showDeleteFileError(msg) {
  const box = document.getElementById('delete-file-error-box');
  const text = document.getElementById('delete-file-error-text');
  if (!box || !text) return;
  if (!msg) {
    box.classList.add('hidden');
    text.textContent = '';
  } else {
    text.textContent = msg;
    box.classList.remove('hidden');
  }
}

function setDeleteFileControlsLocked(locked) {
  deleteFileModalState.isDeleting = locked;
  const closeX = document.getElementById('btn-delete-file-close-x');
  const cancelBtn = document.getElementById('btn-delete-file-cancel');
  const confirmBtn = document.getElementById('btn-delete-file-confirm');
  if (closeX) closeX.disabled = locked;
  if (cancelBtn) cancelBtn.disabled = locked;
  if (confirmBtn) {
    confirmBtn.disabled = locked || deleteFileModalState.pipelineRunning || !deleteFileModalState.loaded;
    confirmBtn.innerHTML = locked
      ? `<span class="material-symbols-rounded" style="font-size: 16px; animation: spin 1s infinite linear;">sync</span><span>Deleting...</span>`
      : `<span class="material-symbols-rounded" style="font-size: 16px;">delete</span><span>Delete</span>`;
  }
}

function closeDeleteFileModal() {
  if (deleteFileModalState.isDeleting) return;
  document.getElementById('modal-delete-file')?.classList.remove('open');
}

async function openDeleteFileModal(relPath) {
  const modal = document.getElementById('modal-delete-file');
  if (!modal) return;

  deleteFileModalState.path = relPath;
  deleteFileModalState.isDeleting = false;
  deleteFileModalState.pipelineRunning = false;
  deleteFileModalState.loaded = false;

  const titleEl = document.getElementById('delete-file-modal-title');
  const pathEl = document.getElementById('delete-file-modal-path');
  const summaryEl = document.getElementById('delete-file-modal-summary');
  const typeEl = document.getElementById('delete-file-type');
  const contentsEl = document.getElementById('delete-file-contents');
  const sizeEl = document.getElementById('delete-file-size');
  const warnEl = document.getElementById('delete-file-pipeline-warning');
  const feedEl = document.getElementById('delete-file-feed-notice');
  const feedTextEl = document.getElementById('delete-file-feed-text');
  const expandBtn = document.getElementById('btn-delete-file-expand');
  const listEl = document.getElementById('delete-file-list');

  const leafName = relPath.split('/').filter(Boolean).pop() || relPath;
  if (titleEl) titleEl.textContent = `Delete ${leafName}`;
  if (pathEl) pathEl.textContent = `apps/patched/${relPath}`;
  if (summaryEl) summaryEl.textContent = 'Inspecting item details...';
  if (typeEl) typeEl.textContent = 'Checking...';
  if (contentsEl) contentsEl.textContent = 'Checking...';
  if (sizeEl) sizeEl.textContent = 'Checking...';
  if (warnEl) warnEl.classList.add('hidden');
  if (feedEl) feedEl.classList.add('hidden');
  if (feedTextEl) feedTextEl.textContent = '';
  if (listEl) listEl.innerHTML = '';
  setDeleteFileExpandable(false);
  setDeleteFileListExpanded(false);
  showDeleteFileError('');

  setDeleteFileControlsLocked(false);
  modal.classList.add('open');

  try {
    const res = await fetch(`/api/files/info?path=${encodeURIComponent(relPath)}`, { cache: 'no-store' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    if (deleteFileModalState.path !== relPath) return;

    deleteFileModalState.pipelineRunning = Boolean(data.pipeline_running);
    deleteFileModalState.loaded = true;
    if (warnEl) warnEl.classList.toggle('hidden', !deleteFileModalState.pipelineRunning);

    if (titleEl) titleEl.textContent = data.is_dir ? `Delete ${data.name}/` : `Delete ${data.name}`;
    if (summaryEl) {
      summaryEl.textContent = data.is_dir
        ? 'This directory and all files inside it will be permanently deleted.'
        : 'This file will be permanently deleted from disk.';
    }
    if (typeEl) typeEl.textContent = data.is_dir ? 'Directory' : 'File';

    if (contentsEl) {
      if (data.is_dir) {
        const fileWord = data.file_count === 1 ? 'file' : 'files';
        const subText = data.dir_count > 0
          ? ` across ${data.dir_count} ${data.dir_count === 1 ? 'subfolder' : 'subfolders'}`
          : '';
        contentsEl.textContent = `${data.file_count} ${fileWord}${subText}`;
      } else {
        contentsEl.textContent = '1 file';
      }
    }
    if (sizeEl) sizeEl.textContent = data.formatted_size || '0 B';

    const fileEntries = Array.isArray(data.files) ? data.files : [];
    if (expandBtn && listEl) {
      if (data.is_dir && fileEntries.length > 0) {
        let rows = fileEntries.map((entry) => `
          <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; font-size: 0.75rem; font-family: var(--font-mono);">
            <span style="color: var(--text-muted); word-break: break-all; min-width: 0;" title="${escapeHtml(entry.path)}">${escapeHtml(entry.path)}</span>
            <span style="color: var(--text-main); flex-shrink: 0; white-space: nowrap;">${escapeHtml(entry.formatted_size || '0 B')}</span>
          </div>
        `).join('');
        if (data.files_truncated) {
          rows += `<div style="font-size: 0.75rem; color: var(--text-dim); font-style: italic;">Showing first ${fileEntries.length} of ${data.file_count} files...</div>`;
        }
        listEl.innerHTML = rows;
        setDeleteFileExpandable(true);
      } else {
        setDeleteFileExpandable(false);
        listEl.innerHTML = '';
      }
      setDeleteFileListExpanded(false);
    }

    const affected = Array.isArray(data.affected_versions) ? data.affected_versions : [];
    if (feedEl && feedTextEl) {
      if (affected.length > 0) {
        const verCount = affected.length;
        feedTextEl.textContent = `This will also remove ${verCount} ${verCount === 1 ? 'version' : 'versions'} from patched.json and update Obtainium / F-Droid feeds. config.yaml and apps/original/ are not modified.`;
        feedEl.classList.remove('hidden');
      } else {
        feedEl.classList.add('hidden');
      }
    }

    setDeleteFileControlsLocked(false);
  } catch (e) {
    if (deleteFileModalState.path !== relPath) return;
    if (summaryEl) summaryEl.textContent = 'Could not load item details.';
    if (typeEl) typeEl.textContent = 'Unknown';
    if (contentsEl) contentsEl.textContent = 'Unknown';
    if (sizeEl) sizeEl.textContent = 'Unknown';
    showDeleteFileError(e.message);
  }
}

async function confirmDeleteFile() {
  const relPath = deleteFileModalState.path;
  if (!relPath || deleteFileModalState.isDeleting || deleteFileModalState.pipelineRunning || !deleteFileModalState.loaded) {
    return;
  }

  showDeleteFileError('');
  setDeleteFileControlsLocked(true);

  try {
    const res = await fetch(`/api/files?path=${encodeURIComponent(relPath)}`, {
      method: 'DELETE',
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Deletion failed (HTTP ${res.status})`);
    }

    setDeleteFileControlsLocked(false);
    closeDeleteFileModal();

    const freedMsg = data.freed_bytes > 0 ? ` (freed ${data.formatted_freed})` : '';
    showToast(`Deleted ${data.name}${freedMsg}`, 'success');

    loadFiles(state.currentFilesPath || '');
    loadStatus();
    if (data.registry_updated) {
      loadConfig();
    }
  } catch (e) {
    setDeleteFileControlsLocked(false);
    showDeleteFileError(e.message);
    showToast(`Error deleting item: ${e.message}`, 'error');
  }
}

// ============================================================================
// Card Overflow Menu (⋮)
// ============================================================================

function initCardMoreMenuListeners() {
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.card-more-wrap')) {
      closeAllCardMoreMenus();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeAllCardMoreMenus();
      if (document.getElementById('modal-delete-app')?.classList.contains('open')) {
        closeDeleteAppModal();
      }
      if (document.getElementById('modal-delete-file')?.classList.contains('open')) {
        closeDeleteFileModal();
      }
    }
  });
}

function closeAllCardMoreMenus(exceptPkg = null) {
  document.querySelectorAll('.card-more-menu.open').forEach((menu) => {
    if (exceptPkg && menu.id === `more-menu-${exceptPkg}`) return;
    menu.classList.remove('open');
    menu.closest('.app-card')?.classList.remove('menu-open');
    const btn = menu.parentElement?.querySelector('[aria-haspopup="true"]');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  });
}

function toggleCardMoreMenu(pkg, event) {
  if (event) event.stopPropagation();
  const menu = document.getElementById(`more-menu-${pkg}`);
  const btn = document.getElementById(`more-btn-${pkg}`);
  if (!menu) return;

  const willOpen = !menu.classList.contains('open');
  closeAllCardMoreMenus(pkg);

  if (willOpen) {
    menu.classList.add('open');
    menu.closest('.app-card')?.classList.add('menu-open');
    if (btn) btn.setAttribute('aria-expanded', 'true');
  } else {
    menu.classList.remove('open');
    menu.closest('.app-card')?.classList.remove('menu-open');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }
}

// ============================================================================
// Manual Base Package Upload Modal (.apk / .xapk, chunked)
// ============================================================================

const uploadPackageState = {
  pkg: '',
  originalRoot: 'apps/original',
  file: null,
  ext: '',
  versionsOnDisk: [],
  suggestedVersions: [],
  inspected: null,
  inspectSeq: 0,
  inspecting: false,
  versionTouchedByUser: false,
  packageMismatch: false,
  splitOnlyError: false,
  allowServerAutoVersion: false,
  isUploading: false,
  abortRequested: false,
  activeXhr: null,
  activeUploadId: '',
  activeVersion: '',
};

function formatUploadBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx === 0 ? 0 : 2)} ${units[idx]}`;
}

function initUploadPackageModalListeners() {
  const modal = document.getElementById('modal-upload-package');
  const closeX = document.getElementById('btn-upload-modal-close-x');
  const cancelBtn = document.getElementById('btn-upload-cancel');
  const submitBtn = document.getElementById('btn-upload-submit');
  const versionInput = document.getElementById('upload-version-input');
  const dropzone = document.getElementById('upload-dropzone');
  const fileInput = document.getElementById('upload-file-input');

  closeX?.addEventListener('click', () => closeUploadPackageModal());
  cancelBtn?.addEventListener('click', () => {
    if (uploadPackageState.isUploading) {
      cancelActivePackageUpload();
    } else {
      closeUploadPackageModal();
    }
  });
  modal?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-upload-package' && !uploadPackageState.isUploading) {
      closeUploadPackageModal();
    }
  });

  versionInput?.addEventListener('input', () => {
    uploadPackageState.versionTouchedByUser = Boolean((versionInput.value || '').trim());
    renderUploadInspectionState();
    updateUploadDestinationPreview();
  });

  dropzone?.addEventListener('click', () => {
    if (!uploadPackageState.isUploading) fileInput?.click();
  });
  dropzone?.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && !uploadPackageState.isUploading) {
      e.preventDefault();
      fileInput?.click();
    }
  });
  dropzone?.addEventListener('dragover', (e) => {
    e.preventDefault();
    if (!uploadPackageState.isUploading) {
      dropzone.style.borderColor = 'var(--primary-cyan)';
      dropzone.style.background = 'rgba(32, 207, 206, 0.08)';
    }
  });
  dropzone?.addEventListener('dragleave', () => {
    dropzone.style.borderColor = 'var(--border-subtle)';
    dropzone.style.background = 'var(--bg-surface-elevated)';
  });
  dropzone?.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.style.borderColor = 'var(--border-subtle)';
    dropzone.style.background = 'var(--bg-surface-elevated)';
    if (uploadPackageState.isUploading) return;
    const droppedFile = e.dataTransfer?.files?.[0];
    if (droppedFile) handleSelectedUploadFile(droppedFile);
  });

  fileInput?.addEventListener('change', (e) => {
    const chosen = e.target?.files?.[0];
    if (chosen) handleSelectedUploadFile(chosen);
  });

  submitBtn?.addEventListener('click', () => {
    startChunkedPackageUpload();
  });
}

function showUploadError(msg) {
  const box = document.getElementById('upload-error-box');
  const txt = document.getElementById('upload-error-text');
  if (txt) txt.textContent = msg || '';
  if (box) {
    if (msg) box.classList.remove('hidden');
    else box.classList.add('hidden');
  }
}

function getConfiguredArchForPackage(pkg) {
  const sysArch = state.systemArch || 'arm64-v8a';
  const app = (state.configuredApps || []).find(a => (a.package || a.package_name) === pkg);
  return (app && (app.override_arch || app.architecture)) || sysArch;
}

function applyDetectedUploadVersion(ver) {
  const versionInput = document.getElementById('upload-version-input');
  if (versionInput && ver) {
    versionInput.value = ver;
    uploadPackageState.versionTouchedByUser = false;
    renderUploadInspectionState();
    updateUploadDestinationPreview();
  }
}

function resetUploadInspectionUI() {
  uploadPackageState.inspected = null;
  uploadPackageState.inspecting = false;
  uploadPackageState.packageMismatch = false;
  uploadPackageState.splitOnlyError = false;
  uploadPackageState.allowServerAutoVersion = false;
  const box = document.getElementById('upload-inspect-box');
  const chips = document.getElementById('upload-inspect-chips');
  const note = document.getElementById('upload-inspect-note');
  if (box) box.classList.add('hidden');
  if (chips) chips.innerHTML = '';
  if (note) {
    note.classList.add('hidden');
    note.innerHTML = '';
  }
}

function renderUploadInspectionState() {
  const box = document.getElementById('upload-inspect-box');
  const statusEl = document.getElementById('upload-inspect-status');
  const chipsEl = document.getElementById('upload-inspect-chips');
  const noteEl = document.getElementById('upload-inspect-note');
  if (!box) return;

  if (!uploadPackageState.file) {
    box.classList.add('hidden');
    return;
  }

  box.classList.remove('hidden');

  if (uploadPackageState.inspecting) {
    if (statusEl) {
      statusEl.textContent = 'Inspecting...';
      statusEl.style.color = 'var(--primary-cyan)';
    }
    if (chipsEl) chipsEl.innerHTML = '';
    if (noteEl) noteEl.classList.add('hidden');
    return;
  }

  const info = uploadPackageState.inspected;
  if (!info) {
    box.classList.add('hidden');
    return;
  }

  const targetPkg = uploadPackageState.pkg;
  const targetArch = getConfiguredArchForPackage(targetPkg);
  const currentVer = (document.getElementById('upload-version-input')?.value || '').trim();
  const chips = [];
  const notes = [];

  if (!info.ok) {
    if (statusEl) {
      statusEl.textContent = 'Server check pending';
      statusEl.style.color = 'var(--text-dim)';
    }
    if (info.abis && info.abis.length > 0) {
      chips.push(`<span class="meta-chip" style="font-family: var(--font-mono);">ABI: ${escapeHtml(info.abis.join(', '))}</span>`);
    }
    notes.push(`<span style="color: var(--text-muted);">Could not inspect archive locally (${escapeHtml(info.error || 'unsupported structure')}). You can still upload (leave Target Version blank to auto-detect on the server).</span>`);
  } else {
    const pkgMatches = !info.packageName || info.packageName === targetPkg;
    const pkgIcon = pkgMatches ? '✓' : '✗';
    const pkgColor = pkgMatches ? 'var(--color-success, #10b981)' : 'var(--color-danger)';
    if (info.packageName) {
      chips.push(`<span class="meta-chip" style="font-family: var(--font-mono); border-color: ${pkgColor}; color: ${pkgColor};">${pkgIcon} ${escapeHtml(info.packageName)}</span>`);
    }

    if (info.versionName) {
      const vcSuffix = info.versionCode !== null && info.versionCode !== undefined ? ` (vc ${info.versionCode})` : '';
      chips.push(`<span class="meta-chip" style="font-family: var(--font-mono);">v${escapeHtml(info.versionName)}${escapeHtml(vcSuffix)}</span>`);
    }

    if (info.abis && info.abis.length > 0) {
      const archMatch = targetArch === 'universal' || targetArch === 'all' || info.abis.includes(targetArch);
      const archColor = archMatch ? 'var(--color-success, #10b981)' : 'var(--color-warning)';
      const archIcon = archMatch ? '✓' : '⚠';
      chips.push(`<span class="meta-chip" style="font-family: var(--font-mono); border-color: ${archColor}; color: ${archColor};">${archIcon} ${escapeHtml(info.abis.join(', '))}</span>`);
      if (!archMatch) {
        notes.push(`<span style="color: var(--color-warning);">ABI mismatch: package has ${escapeHtml(info.abis.join(', '))}, but ${escapeHtml(targetPkg)} targets ${escapeHtml(targetArch)}.</span>`);
      }
    } else {
      chips.push(`<span class="meta-chip" style="font-family: var(--font-mono);">No native libs</span>`);
    }

    if (info.isSplitBundle && info.format === 'apk') {
      notes.push(`<span style="color: var(--color-danger);">This is a split APK, not a standalone base APK. Upload a full .xapk/.apkm/.apks bundle or standalone .apk instead.</span>`);
    } else if (!pkgMatches) {
      notes.push(`<span style="color: var(--color-danger);">Package mismatch: file is <code>${escapeHtml(info.packageName)}</code>, expected <code>${escapeHtml(targetPkg)}</code>.</span>`);
    } else if (info.versionName && currentVer && currentVer !== info.versionName) {
      const safeVer = escapeHtml(info.versionName).replace(/'/g, "\\'");
      notes.push(`<span style="color: var(--color-warning);">Target Version differs from manifest (<code>${escapeHtml(info.versionName)}</code>). <button type="button" class="meta-chip clickable" style="font-size: 0.72rem; font-family: var(--font-mono); margin-left: 4px;" onclick="applyDetectedUploadVersion('${safeVer}')">Use detected</button></span>`);
    }

    if (Array.isArray(info.warnings)) {
      for (const w of info.warnings) {
        if (!info.isSplitBundle || info.format !== 'apk') {
          notes.push(`<span style="color: var(--color-warning);">${escapeHtml(w)}</span>`);
        }
      }
    }

    if (statusEl) {
      if (uploadPackageState.packageMismatch || uploadPackageState.splitOnlyError) {
        statusEl.textContent = 'Blocked';
        statusEl.style.color = 'var(--color-danger)';
      } else if (notes.length > 0) {
        statusEl.textContent = 'Warning';
        statusEl.style.color = 'var(--color-warning)';
      } else {
        statusEl.textContent = 'Verified';
        statusEl.style.color = 'var(--color-success, #10b981)';
      }
    }
  }

  if (chipsEl) chipsEl.innerHTML = chips.join('');
  if (noteEl) {
    if (notes.length > 0) {
      noteEl.innerHTML = notes.join('<br>');
      noteEl.classList.remove('hidden');
    } else {
      noteEl.innerHTML = '';
      noteEl.classList.add('hidden');
    }
  }
}

async function inspectSelectedUploadFile(file) {
  const seq = ++uploadPackageState.inspectSeq;
  uploadPackageState.inspecting = true;
  uploadPackageState.inspected = null;
  uploadPackageState.packageMismatch = false;
  uploadPackageState.splitOnlyError = false;
  uploadPackageState.allowServerAutoVersion = false;
  renderUploadInspectionState();
  updateUploadDestinationPreview();

  let res;
  if (typeof window.inspectPackageFile === 'function') {
    res = await window.inspectPackageFile(file);
  } else {
    res = { ok: false, format: 'unknown', packageName: null, versionName: null, versionCode: null, abis: [], isSplitBundle: false, warnings: [], error: 'Inspector unavailable.' };
  }

  if (seq !== uploadPackageState.inspectSeq || uploadPackageState.file !== file) {
    return;
  }

  uploadPackageState.inspecting = false;
  uploadPackageState.inspected = res;
  uploadPackageState.packageMismatch = Boolean(res.ok && res.packageName && res.packageName !== uploadPackageState.pkg);
  uploadPackageState.splitOnlyError = Boolean(res.ok && res.format === 'apk' && res.isSplitBundle);
  uploadPackageState.allowServerAutoVersion = Boolean(!res.ok || !res.versionName);

  const versionInput = document.getElementById('upload-version-input');
  if (res.ok && res.versionName && versionInput && !uploadPackageState.versionTouchedByUser) {
    versionInput.value = res.versionName;
  }

  if (uploadPackageState.packageMismatch) {
    showUploadError(`Selected file belongs to "${res.packageName}", not "${uploadPackageState.pkg}".`);
  } else if (uploadPackageState.splitOnlyError) {
    showUploadError('Selected file is a split APK, not a standalone base APK. Upload a standalone .apk or full .xapk/.apkm/.apks bundle.');
  }

  renderUploadInspectionState();
  updateUploadDestinationPreview();
}

function handleSelectedUploadFile(file) {
  showUploadError('');
  const name = file.name || '';
  const match = name.match(/\.(apk|xapk|apkm|apks)$/i);
  if (!match) {
    uploadPackageState.inspectSeq++;
    uploadPackageState.file = null;
    uploadPackageState.ext = '';
    resetUploadInspectionUI();
    const titleEl = document.getElementById('upload-dropzone-title');
    const subEl = document.getElementById('upload-dropzone-sub');
    if (titleEl) titleEl.textContent = 'Click to choose or drag & drop a file';
    if (subEl) subEl.textContent = 'Supports .apk, .xapk, .apkm, and .apks • Uploaded in 5 MB chunks';
    showUploadError('Unsupported file type. Please choose a .apk, .xapk, .apkm, or .apks file.');
    updateUploadDestinationPreview();
    return;
  }

  uploadPackageState.file = file;
  uploadPackageState.ext = match[1].toLowerCase();

  const titleEl = document.getElementById('upload-dropzone-title');
  const subEl = document.getElementById('upload-dropzone-sub');
  if (titleEl) titleEl.textContent = name;
  if (subEl) subEl.textContent = `${formatUploadBytes(file.size)} • .${uploadPackageState.ext.toUpperCase()} ready to upload`;
  inspectSelectedUploadFile(file);
}

function updateUploadDestinationPreview() {
  const versionInput = document.getElementById('upload-version-input');
  const previewEl = document.getElementById('upload-dest-preview');
  const warningEl = document.getElementById('upload-overwrite-warning');
  const submitBtn = document.getElementById('btn-upload-submit');

  const pkg = uploadPackageState.pkg || 'com.example';
  const ver = (versionInput?.value || '').trim();
  const ext = uploadPackageState.ext || 'apk';
  const root = uploadPackageState.originalRoot || 'apps/original';

  if (previewEl) {
    const verDisplay = ver || (uploadPackageState.allowServerAutoVersion ? '<auto-detect>' : '<version>');
    previewEl.textContent = `${root}/${pkg}/${verDisplay}/${pkg}.${ext}`;
  }

  const existsOnDisk = Boolean(ver && uploadPackageState.versionsOnDisk.some(v => v.version === ver));
  if (warningEl) {
    if (existsOnDisk) warningEl.classList.remove('hidden');
    else warningEl.classList.add('hidden');
  }

  const hasInvalidVer = Boolean(ver && /[\/\\]|\.\./.test(ver));
  const missingRequiredVer = !ver && !uploadPackageState.allowServerAutoVersion;
  if (submitBtn) {
    submitBtn.disabled = (
      uploadPackageState.isUploading ||
      uploadPackageState.inspecting ||
      uploadPackageState.packageMismatch ||
      uploadPackageState.splitOnlyError ||
      !uploadPackageState.file ||
      missingRequiredVer ||
      hasInvalidVer
    );
  }
}

function renderUploadSuggestedVersions() {
  const container = document.getElementById('upload-suggested-versions');
  if (!container) return;
  const list = uploadPackageState.suggestedVersions || [];
  if (!list.length) {
    container.style.display = 'none';
    container.innerHTML = '';
    return;
  }

  container.style.display = 'flex';
  container.innerHTML = `<span style="font-size: 0.72rem; color: var(--text-dim);">Suggested:</span>` + list.map(item => `
    <button type="button" class="meta-chip clickable" style="font-size: 0.72rem; font-family: var(--font-mono);" onclick="selectSuggestedUploadVersion('${escapeHtml(item.version).replace(/'/g, "\\'")}')">
      <span>${escapeHtml(item.version)}</span>
      <span style="opacity: 0.7; font-family: var(--font-sans);">(${escapeHtml(item.label)})</span>
    </button>
  `).join('');
}

function selectSuggestedUploadVersion(ver) {
  const versionInput = document.getElementById('upload-version-input');
  if (versionInput) {
    versionInput.value = ver;
    uploadPackageState.versionTouchedByUser = true;
    renderUploadInspectionState();
    updateUploadDestinationPreview();
  }
}

function renderExistingOriginalVersions() {
  const container = document.getElementById('upload-existing-list');
  if (!container) return;
  const list = uploadPackageState.versionsOnDisk || [];
  if (!list.length) {
    container.innerHTML = `<span style="color: var(--text-dim);">No original packages stored on disk for this app yet.</span>`;
    return;
  }

  container.innerHTML = list.map(item => `
    <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--bg-surface-elevated); border: 1px solid var(--border-subtle);">
      <div style="min-width: 0;">
        <div style="font-family: var(--font-mono); font-weight: 600; color: var(--text-main); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">v${escapeHtml(item.version)} &bull; ${escapeHtml(item.filename)}</div>
        <div style="font-size: 0.72rem; color: var(--text-dim);">${escapeHtml(item.size)} &bull; ${escapeHtml(item.mtime)}</div>
      </div>
      <div style="display: flex; align-items: center; gap: 6px; flex-shrink: 0;">
        <button type="button" class="btn btn-primary btn-sm btn-icon-only" title="Patch cached original v${escapeHtml(item.version)}" onclick="patchExistingOriginalVersion('${escapeHtml(uploadPackageState.pkg).replace(/'/g, "\\'")}', '${escapeHtml(item.version).replace(/'/g, "\\'")}')">
          <span class="material-symbols-rounded" style="font-size: 16px;">play_arrow</span>
        </button>
        <button type="button" class="btn btn-danger btn-sm btn-icon-only" title="Delete cached original v${escapeHtml(item.version)}" onclick="deleteOriginalPackageVersion('${escapeHtml(uploadPackageState.pkg).replace(/'/g, "\\'")}', '${escapeHtml(item.version).replace(/'/g, "\\'")}')">
          <span class="material-symbols-rounded" style="font-size: 16px;">delete</span>
        </button>
      </div>
    </div>
  `).join('');
}

async function patchExistingOriginalVersion(pkg, ver) {
  if (uploadPackageState.isUploading || !pkg || !ver) return;
  closeUploadPackageModal();
  await runSingleAppPatch(pkg, ver, true);
}

async function fetchOriginalPackageInfo(pkg, autoFillVersion = false) {
  const existingList = document.getElementById('upload-existing-list');
  if (existingList) existingList.innerHTML = `<span style="color: var(--text-dim);">Checking existing files...</span>`;
  try {
    const res = await fetch(`/api/original/${encodeURIComponent(pkg)}`);
    if (!res.ok) throw new Error('Failed to load original package metadata');
    const data = await res.json();
    uploadPackageState.originalRoot = data.original_root || 'apps/original';
    uploadPackageState.versionsOnDisk = data.versions_on_disk || [];
    uploadPackageState.suggestedVersions = data.suggested_versions || [];

    const versionInput = document.getElementById('upload-version-input');
    if (
      autoFillVersion &&
      versionInput &&
      !uploadPackageState.versionTouchedByUser &&
      !uploadPackageState.inspected?.versionName &&
      !versionInput.value.trim() &&
      uploadPackageState.suggestedVersions.length > 0
    ) {
      versionInput.value = uploadPackageState.suggestedVersions[0].version;
    }

    renderUploadSuggestedVersions();
    renderExistingOriginalVersions();
    updateUploadDestinationPreview();
  } catch (err) {
    if (existingList) {
      existingList.innerHTML = `<span style="color: var(--color-danger);">Could not check existing files: ${escapeHtml(err.message)}</span>`;
    }
  }
}

async function deleteOriginalPackageVersion(pkg, ver) {
  if (uploadPackageState.isUploading) return;
  try {
    const res = await fetch(`/api/original/${encodeURIComponent(pkg)}/${encodeURIComponent(ver)}`, { method: 'DELETE' });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || 'Delete failed');
    }
    showToast(`Removed original v${ver} for ${pkg}`, 'success');
    await fetchOriginalPackageInfo(pkg, false);
  } catch (err) {
    showToast('Failed to delete original file: ' + err.message, 'error');
  }
}

async function openUploadPackageModal(pkg) {
  const modal = document.getElementById('modal-upload-package');
  if (!modal) return;

  const catalogItem = (typeof morpheCatalogData !== 'undefined' && morpheCatalogData && morpheCatalogData[pkg]) ? morpheCatalogData[pkg] : null;
  const friendlyName = catalogItem?.name || getFallbackAppName(pkg);

  uploadPackageState.pkg = pkg;
  uploadPackageState.file = null;
  uploadPackageState.ext = '';
  uploadPackageState.versionsOnDisk = [];
  uploadPackageState.suggestedVersions = [];
  uploadPackageState.inspectSeq++;
  uploadPackageState.versionTouchedByUser = false;
  resetUploadInspectionUI();
  uploadPackageState.isUploading = false;
  uploadPackageState.abortRequested = false;
  uploadPackageState.activeXhr = null;
  uploadPackageState.activeUploadId = '';
  uploadPackageState.activeVersion = '';

  const titleEl = document.getElementById('upload-modal-app-name');
  const pkgEl = document.getElementById('upload-modal-pkg-name');
  const versionInput = document.getElementById('upload-version-input');
  const fileInput = document.getElementById('upload-file-input');
  const dzTitle = document.getElementById('upload-dropzone-title');
  const dzSub = document.getElementById('upload-dropzone-sub');
  const progressBox = document.getElementById('upload-progress-box');
  const patchNowCb = document.getElementById('upload-patch-now-checkbox');

  if (titleEl) titleEl.textContent = `Upload Base Package • ${friendlyName}`;
  if (pkgEl) pkgEl.textContent = pkg;
  if (versionInput) versionInput.value = '';
  if (fileInput) fileInput.value = '';
  if (dzTitle) dzTitle.textContent = 'Click to choose or drag & drop a file';
  if (dzSub) dzSub.textContent = 'Supports .apk, .xapk, .apkm, and .apks • Uploaded in 5 MB chunks';
  if (progressBox) progressBox.classList.add('hidden');
  if (patchNowCb) patchNowCb.checked = false;

  showUploadError('');
  setUploadControlsLocked(false);
  updateUploadDestinationPreview();
  modal.classList.add('open');

  await fetchOriginalPackageInfo(pkg, true);
}

function closeUploadPackageModal() {
  if (uploadPackageState.isUploading) return;
  document.getElementById('modal-upload-package')?.classList.remove('open');
}

function setUploadControlsLocked(locked) {
  uploadPackageState.isUploading = locked;
  const versionInput = document.getElementById('upload-version-input');
  const fileInput = document.getElementById('upload-file-input');
  const closeX = document.getElementById('btn-upload-modal-close-x');
  const cancelBtn = document.getElementById('btn-upload-cancel');
  const submitBtn = document.getElementById('btn-upload-submit');

  if (versionInput) versionInput.disabled = locked;
  if (fileInput) fileInput.disabled = locked;
  if (closeX) closeX.disabled = locked;
  if (cancelBtn) cancelBtn.textContent = locked ? 'Abort Upload' : 'Cancel';
  if (submitBtn) {
    const ver = (versionInput?.value || '').trim();
    const missingRequiredVer = !ver && !uploadPackageState.allowServerAutoVersion;
    submitBtn.disabled = (
      locked ||
      uploadPackageState.inspecting ||
      uploadPackageState.packageMismatch ||
      uploadPackageState.splitOnlyError ||
      !uploadPackageState.file ||
      missingRequiredVer
    );
  }
}

function updateUploadProgressUI(pct, label, detail) {
  const box = document.getElementById('upload-progress-box');
  const bar = document.getElementById('upload-progress-bar');
  const pctEl = document.getElementById('upload-progress-pct');
  const labelEl = document.getElementById('upload-progress-label');
  const detailEl = document.getElementById('upload-progress-detail');

  if (box) box.classList.remove('hidden');
  const clamped = Math.max(0, Math.min(100, Math.round(pct)));
  if (bar) bar.style.width = `${clamped}%`;
  if (pctEl) pctEl.textContent = `${clamped}%`;
  if (labelEl && label) labelEl.textContent = label;
  if (detailEl && detail !== undefined) detailEl.textContent = detail;
}

function generateUploadId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().replace(/-/g, '');
  }
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

function sendSingleUploadChunk(url, blob, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    uploadPackageState.activeXhr = xhr;
    xhr.open('POST', url, true);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && typeof onProgress === 'function') {
        onProgress(e.loaded);
      }
    };

    xhr.onload = () => {
      uploadPackageState.activeXhr = null;
      let parsed = {};
      try {
        parsed = JSON.parse(xhr.responseText || '{}');
      } catch (_) {}
      resolve({ status: xhr.status, data: parsed });
    };

    xhr.onerror = () => {
      uploadPackageState.activeXhr = null;
      reject(new Error('Network error while uploading chunk.'));
    };

    xhr.onabort = () => {
      uploadPackageState.activeXhr = null;
      reject(new Error('UPLOAD_ABORTED'));
    };

    xhr.send(blob);
  });
}

async function cleanupPartialUpload(pkg, ver, uploadId) {
  if (!pkg || !uploadId) return;
  try {
    const qs = new URLSearchParams({ package_name: pkg, version_name: ver || '', upload_id: uploadId });
    await fetch(`/api/original/upload?${qs.toString()}`, { method: 'DELETE' });
  } catch (_) {}
}

async function cancelActivePackageUpload() {
  uploadPackageState.abortRequested = true;
  if (uploadPackageState.activeXhr) {
    uploadPackageState.activeXhr.abort();
  }
  await cleanupPartialUpload(
    uploadPackageState.pkg,
    uploadPackageState.activeVersion,
    uploadPackageState.activeUploadId
  );
  setUploadControlsLocked(false);
  updateUploadProgressUI(0, 'Upload cancelled', '');
  document.getElementById('upload-progress-box')?.classList.add('hidden');
  showToast('Package upload cancelled.', 'info');
}

async function startChunkedPackageUpload() {
  const pkg = uploadPackageState.pkg;
  const ver = (document.getElementById('upload-version-input')?.value || '').trim();
  const file = uploadPackageState.file;
  const ext = uploadPackageState.ext;

  if (!pkg || !file || !ext) return;
  if (uploadPackageState.packageMismatch || uploadPackageState.splitOnlyError) return;
  if (!ver && !uploadPackageState.allowServerAutoVersion) {
    showUploadError('Please enter a Target Version.');
    return;
  }
  if (ver && /[\/\\]|\.\./.test(ver)) {
    showUploadError('Version name cannot contain slashes or "..".');
    return;
  }

  showUploadError('');
  uploadPackageState.abortRequested = false;
  uploadPackageState.activeVersion = ver;
  setUploadControlsLocked(true);

  let chunkSize = 5 * 1024 * 1024; // 5 MB default (safely under Cloudflare 100 MB cap)
  const minChunkSize = 512 * 1024;  // 512 KB floor for strict proxy limits
  let finalResult = null;

  try {
    while (true) {
      const uploadId = generateUploadId();
      uploadPackageState.activeUploadId = uploadId;
      const totalChunks = Math.max(1, Math.ceil(file.size / chunkSize));
      let hitPayloadTooLarge = false;

      for (let chunkIndex = 0; chunkIndex < totalChunks; chunkIndex++) {
        if (uploadPackageState.abortRequested) {
          throw new Error('UPLOAD_ABORTED');
        }

        const start = chunkIndex * chunkSize;
        const end = Math.min(file.size, start + chunkSize);
        const blob = file.slice(start, end);

        const qs = new URLSearchParams({
          package_name: pkg,
          version_name: ver,
          ext,
          upload_id: uploadId,
          chunk_index: String(chunkIndex),
          total_chunks: String(totalChunks),
        });

        updateUploadProgressUI(
          (start / file.size) * 100,
          `Uploading chunk ${chunkIndex + 1} of ${totalChunks}...`,
          `${formatUploadBytes(start)} / ${formatUploadBytes(file.size)} (${formatUploadBytes(chunkSize)} chunks)`
        );

        const resp = await sendSingleUploadChunk(`/api/original/upload?${qs.toString()}`, blob, (loaded) => {
          const totalLoaded = Math.min(file.size, start + loaded);
          updateUploadProgressUI(
            (totalLoaded / file.size) * 100,
            `Uploading chunk ${chunkIndex + 1} of ${totalChunks}...`,
            `${formatUploadBytes(totalLoaded)} / ${formatUploadBytes(file.size)}`
          );
        });

        if (resp.status === 413) {
          await cleanupPartialUpload(pkg, ver, uploadId);
          if (chunkSize > minChunkSize) {
            chunkSize = Math.max(minChunkSize, Math.floor(chunkSize / 2));
            hitPayloadTooLarge = true;
            updateUploadProgressUI(
              0,
              `Proxy size limit hit — retrying with ${formatUploadBytes(chunkSize)} chunks...`,
              ''
            );
            break;
          }
          throw new Error('Upload rejected by proxy/tunnel (HTTP 413 Payload Too Large) even at 512 KB chunks.');
        }

        if (resp.status < 200 || resp.status >= 300) {
          await cleanupPartialUpload(pkg, ver, uploadId);
          throw new Error(resp.data?.detail || `Upload failed with HTTP ${resp.status}`);
        }

        if (chunkIndex === totalChunks - 1) {
          finalResult = resp.data;
        }
      }

      if (!hitPayloadTooLarge) {
        break;
      }
    }

    const resolvedVer = finalResult?.version_name || ver;
    updateUploadProgressUI(100, 'Upload complete!', `${finalResult?.filename || `${pkg}.${ext}`} (${formatUploadBytes(file.size)})`);
    showToast(`Uploaded ${finalResult?.filename || `${pkg}.${ext}`} for v${resolvedVer}`, 'success');
    const serverWarnings = finalResult?.inspection?.warnings;
    if (Array.isArray(serverWarnings)) {
      for (const w of serverWarnings) {
        showToast(w, 'warning');
      }
    }

    const patchNow = Boolean(document.getElementById('upload-patch-now-checkbox')?.checked);
    setUploadControlsLocked(false);
    closeUploadPackageModal();

    if (patchNow) {
      await runSingleAppPatch(pkg, resolvedVer, true);
    }
  } catch (err) {
    if (err.message === 'UPLOAD_ABORTED' || uploadPackageState.abortRequested) {
      return;
    }
    await cleanupPartialUpload(pkg, ver, uploadPackageState.activeUploadId);
    setUploadControlsLocked(false);
    showUploadError(err.message || 'Upload failed.');
    showToast(`Upload failed: ${err.message}`, 'error');
  }
}

// ============================================================================
// Custom Patch Run Modal (Split button options)
// ============================================================================

const customPatchState = {
  pkg: '',
  versionsOnDisk: [],
  suggestedVersions: [],
  localOnlyTouched: false,
};

function initCustomPatchModalListeners() {
  const modal = document.getElementById('modal-custom-patch');
  const closeX = document.getElementById('btn-custom-patch-close-x');
  const cancelBtn = document.getElementById('btn-custom-patch-cancel');
  const submitBtn = document.getElementById('btn-custom-patch-submit');
  const versionInput = document.getElementById('custom-patch-version-input');
  const localOnlyCb = document.getElementById('custom-patch-local-only');

  closeX?.addEventListener('click', closeCustomPatchModal);
  cancelBtn?.addEventListener('click', closeCustomPatchModal);
  modal?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-custom-patch') closeCustomPatchModal();
  });

  versionInput?.addEventListener('input', () => {
    if (!customPatchState.localOnlyTouched && localOnlyCb) {
      const ver = (versionInput.value || '').trim();
      localOnlyCb.checked = Boolean(ver && customPatchState.versionsOnDisk.some(v => v.version === ver));
    }
    updateCustomPatchHint();
  });

  localOnlyCb?.addEventListener('change', () => {
    customPatchState.localOnlyTouched = true;
    updateCustomPatchHint();
  });

  submitBtn?.addEventListener('click', () => submitCustomPatchModal());
}

function closeCustomPatchModal() {
  document.getElementById('modal-custom-patch')?.classList.remove('open');
}

function updateCustomPatchHint() {
  const hintBox = document.getElementById('custom-patch-hint-box');
  const submitBtn = document.getElementById('btn-custom-patch-submit');
  const versionInput = document.getElementById('custom-patch-version-input');
  const localOnlyCb = document.getElementById('custom-patch-local-only');
  if (!hintBox) return;

  const ver = (versionInput?.value || '').trim();
  const localOnly = Boolean(localOnlyCb?.checked);
  const hasInvalidVer = Boolean(ver && /[\/\\]|\.\./.test(ver));

  if (submitBtn) submitBtn.disabled = hasInvalidVer;

  if (hasInvalidVer) {
    hintBox.textContent = 'Version name cannot contain slashes or "..".';
    hintBox.classList.remove('hidden');
    return;
  }

  const isOnDisk = Boolean(ver && customPatchState.versionsOnDisk.some(v => v.version === ver));
  if (localOnly && ver && !isOnDisk) {
    hintBox.textContent = `v${ver} is not currently cached in apps/original/${customPatchState.pkg}/ — this local-only run will fail unless a matching suffixed folder exists on disk.`;
    hintBox.classList.remove('hidden');
  } else if (localOnly && !ver) {
    hintBox.textContent = 'Auto + Local-only: resolves target version from your patch repo and uses it only if already cached on disk (skips downloading).';
    hintBox.classList.remove('hidden');
  } else {
    hintBox.textContent = '';
    hintBox.classList.add('hidden');
  }
}

function selectCustomPatchVersion(ver, sourceType) {
  const versionInput = document.getElementById('custom-patch-version-input');
  const localOnlyCb = document.getElementById('custom-patch-local-only');
  if (!versionInput) return;

  versionInput.value = ver || '';
  if (localOnlyCb) {
    if (sourceType === 'disk') {
      localOnlyCb.checked = true;
    } else if (sourceType === 'auto') {
      localOnlyCb.checked = false;
    } else {
      localOnlyCb.checked = Boolean(ver && customPatchState.versionsOnDisk.some(v => v.version === ver));
    }
    customPatchState.localOnlyTouched = false;
  }
  updateCustomPatchHint();
}

function renderCustomPatchVersionChips() {
  const container = document.getElementById('custom-patch-version-chips');
  if (!container) return;

  const chips = [
    `<button type="button" class="meta-chip clickable" style="font-size: 0.72rem;" onclick="selectCustomPatchVersion('', 'auto')"><span>Auto (patch repo)</span></button>`
  ];
  const seen = new Set();

  for (const item of (customPatchState.versionsOnDisk || [])) {
    if (!item?.version || seen.has(item.version)) continue;
    seen.add(item.version);
    const safeVer = escapeHtml(item.version).replace(/'/g, "\\'");
    chips.push(
      `<button type="button" class="meta-chip clickable" style="font-size: 0.72rem; font-family: var(--font-mono); border-color: var(--primary-cyan);" onclick="selectCustomPatchVersion('${safeVer}', 'disk')">` +
      `<span>${escapeHtml(item.version)}</span>` +
      `<span style="opacity: 0.75; font-family: var(--font-sans);">(On disk)</span>` +
      `</button>`
    );
  }

  for (const item of (customPatchState.suggestedVersions || [])) {
    if (!item?.version || seen.has(item.version)) continue;
    seen.add(item.version);
    const safeVer = escapeHtml(item.version).replace(/'/g, "\\'");
    chips.push(
      `<button type="button" class="meta-chip clickable" style="font-size: 0.72rem; font-family: var(--font-mono);" onclick="selectCustomPatchVersion('${safeVer}', 'suggested')">` +
      `<span>${escapeHtml(item.version)}</span>` +
      `<span style="opacity: 0.7; font-family: var(--font-sans);">(${escapeHtml(item.label)})</span>` +
      `</button>`
    );
  }

  container.innerHTML = chips.join('');
}

async function openCustomPatchModal(pkg) {
  const modal = document.getElementById('modal-custom-patch');
  if (!modal) return;

  const catalogItem = (typeof morpheCatalogData !== 'undefined' && morpheCatalogData && morpheCatalogData[pkg]) ? morpheCatalogData[pkg] : null;
  const friendlyName = catalogItem?.name || getFallbackAppName(pkg);

  customPatchState.pkg = pkg;
  customPatchState.versionsOnDisk = [];
  customPatchState.suggestedVersions = [];
  customPatchState.localOnlyTouched = false;

  const titleEl = document.getElementById('custom-patch-modal-app-name');
  const pkgEl = document.getElementById('custom-patch-modal-pkg-name');
  const versionInput = document.getElementById('custom-patch-version-input');
  const localOnlyCb = document.getElementById('custom-patch-local-only');
  const chipsEl = document.getElementById('custom-patch-version-chips');

  if (titleEl) titleEl.textContent = `Custom Patch Run • ${friendlyName}`;
  if (pkgEl) pkgEl.textContent = pkg;
  if (versionInput) versionInput.value = '';
  if (localOnlyCb) localOnlyCb.checked = false;
  if (chipsEl) chipsEl.innerHTML = `<span style="font-size: 0.72rem; color: var(--text-dim);">Loading versions...</span>`;

  updateCustomPatchHint();
  modal.classList.add('open');

  try {
    const res = await fetch(`/api/original/${encodeURIComponent(pkg)}`);
    if (!res.ok) throw new Error('Failed to load version metadata');
    const data = await res.json();
    if (customPatchState.pkg !== pkg) return;
    customPatchState.versionsOnDisk = data.versions_on_disk || [];
    customPatchState.suggestedVersions = data.suggested_versions || [];
    renderCustomPatchVersionChips();
    updateCustomPatchHint();
  } catch (_) {
    if (customPatchState.pkg === pkg) {
      renderCustomPatchVersionChips();
    }
  }
}

async function submitCustomPatchModal() {
  const pkg = customPatchState.pkg;
  if (!pkg) return;
  const ver = (document.getElementById('custom-patch-version-input')?.value || '').trim();
  const localOnly = Boolean(document.getElementById('custom-patch-local-only')?.checked);
  if (ver && /[\/\\]|\.\./.test(ver)) {
    updateCustomPatchHint();
    return;
  }
  closeCustomPatchModal();
  await runSingleAppPatch(pkg, ver || null, localOnly);
}


