// ---------------------------------------------------------------------------
// Obtainium Extra (Non-Patched) Sources Manager & GitHub Wizard
// Manages tools/automorph-data/state/non_patched_sources.json via web APIs.
// Note: Obtainium uses Dart RegExp (ECMAScript semantics): strictly
// case-sensitive with no inline flags like (?i).
// ---------------------------------------------------------------------------

(function () {
  'use strict';

  const INLINE_FLAG_RE = /\(\?[imsuxaL-]+(?:[:)])/;

  const obxState = {
    activeSubTab: 'sync',
    sources: [],
    defaultArch: 'arm64-v8a',
    loaded: false,
    dirty: false,
    pendingDeleteId: null,

    // Wizard state
    editingOriginalId: null,
    editingSavedSettings: null,
    inspectData: null,        // response from /github/inspect
    selectedAsset: null,      // asset object from latest_release.assets
    autoRegex: '',
    autoWarnings: [],
    idTouched: false,
    nameTouched: false,
    authorTouched: false,
    apkInspectSeq: 0,
    apkInspectInFlight: false,
    regexValid: true,
    regexError: null,
    regexManualMode: false,
  };

  function esc(str) {
    if (typeof escapeHtml === 'function') return escapeHtml(str);
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function toast(msg, type = 'info') {
    if (typeof showToast === 'function') showToast(msg, type);
  }

  function formatSize(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return '—';
    const units = ['B', 'KB', 'MB', 'GB'];
    let val = n;
    let i = 0;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatShortDate(iso) {
    if (!iso) return '';
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
    } catch {
      return '';
    }
  }

  function parseAdditionalSettings(raw) {
    if (!raw) return {};
    if (typeof raw === 'object') return raw;
    try {
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch {
      return {};
    }
  }

  function detectArchFromFilename(name) {
    const stem = String(name || '').replace(/\.apk$/i, '');
    const m = stem.match(/(?<![A-Za-z0-9])(arm64[-_]v8a|armeabi[-_]v7a|arm[-_]v7a|x86[-_]64|aarch64|armv8a|armv8|armv7a|armv7|armeabi|arm64|arm32|amd64|x64|x86|universal|noarch)(?![A-Za-z0-9])/i);
    if (!m) return null;
    const key = m[1].toLowerCase();
    const map = {
      'arm64-v8a': 'arm64-v8a', 'arm64_v8a': 'arm64-v8a', 'arm64': 'arm64-v8a',
      'armv8a': 'arm64-v8a', 'armv8': 'arm64-v8a', 'aarch64': 'arm64-v8a',
      'armeabi-v7a': 'armeabi-v7a', 'armeabi_v7a': 'armeabi-v7a', 'arm-v7a': 'armeabi-v7a',
      'armeabi': 'armeabi-v7a', 'armv7a': 'armeabi-v7a', 'armv7': 'armeabi-v7a', 'arm32': 'armeabi-v7a',
      'x86_64': 'x86_64', 'x86-64': 'x86_64', 'amd64': 'x86_64', 'x64': 'x86_64',
      'x86': 'x86', 'universal': 'universal', 'noarch': 'universal',
    };
    return map[key] || null;
  }

  function validateRegexClient(pattern) {
    if (!pattern) return { regex: null, error: null };
    if (INLINE_FLAG_RE.test(pattern)) {
      return {
        regex: null,
        error: 'Inline regex flags like (?i) are not supported by Obtainium (Dart RegExp is strictly case-sensitive).',
      };
    }
    try {
      return { regex: new RegExp(pattern), error: null };
    } catch (err) {
      return { regex: null, error: `Invalid regular expression: ${err.message}` };
    }
  }

  function evaluateAssetsClient(pattern, assets, autoMatchArch) {
    const { regex, error } = validateRegexClient(pattern);
    if (error) {
      return { status: 'invalid', error, matched: [], total: assets.length };
    }
    const matched = !pattern ? [...assets] : assets.filter(name => regex.test(name));
    let status = 'ok';
    if (matched.length === 0) {
      status = 'broken';
    } else if (matched.length > 1) {
      if (autoMatchArch) {
        const arches = matched.map(detectArchFromFilename);
        const allKnown = arches.every(Boolean);
        const allUnique = new Set(arches).size === arches.length;
        status = (allKnown && allUnique) ? 'ok' : 'ambiguous';
      } else {
        status = 'ambiguous';
      }
    }
    return { status, error: null, matched, total: assets.length };
  }

  // -------------------------------------------------------------------------
  // Sub-tabs inside #modal-obtainium
  // -------------------------------------------------------------------------

  function switchSubTab(tab) {
    obxState.activeSubTab = tab === 'extras' ? 'extras' : 'sync';
    document.querySelectorAll('.obx-subtab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.obxTab === obxState.activeSubTab);
    });
    document.getElementById('obtainium-pane-sync')?.classList.toggle('hidden', obxState.activeSubTab !== 'sync');
    document.getElementById('obtainium-pane-extras')?.classList.toggle('hidden', obxState.activeSubTab !== 'extras');

    if (obxState.activeSubTab === 'extras') {
      loadExtrasList();
    } else if (obxState.dirty) {
      obxState.dirty = false;
      if (typeof openObtainiumModal === 'function') {
        openObtainiumModal();
      }
    }
  }

  function updateTabCountBadge() {
    const el = document.getElementById('obtainium-extras-tab-count');
    if (el) el.textContent = String(obxState.sources.length);
  }

  async function loadExtrasList() {
    const listEl = document.getElementById('obtainium-extras-list');
    try {
      const res = await fetch('/api/obtainium/extras');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      obxState.sources = Array.isArray(data.sources) ? data.sources : [];
      if (data.default_arch) obxState.defaultArch = data.default_arch;
      obxState.loaded = true;
      updateTabCountBadge();
      renderExtrasList();
      return obxState.sources;
    } catch (err) {
      if (listEl) {
        listEl.innerHTML = `<div class="obx-empty-state"><span class="material-symbols-rounded" style="color: var(--color-danger);">error</span><div>Failed to load extra sources: ${esc(err.message)}</div></div>`;
      }
      return [];
    }
  }

  function renderExtrasList() {
    const listEl = document.getElementById('obtainium-extras-list');
    if (!listEl) return;

    if (!obxState.sources.length) {
      listEl.innerHTML = `
        <div class="obx-empty-state">
          <span class="material-symbols-rounded" style="font-size: 32px; opacity: 0.6;">playlist_add</span>
          <div style="font-weight: 600; color: var(--text-main);">No extra sources yet</div>
          <div style="font-size: 0.8rem; color: var(--text-muted); max-width: 380px;">
            Add non-patched apps like microG from GitHub so Obtainium tracks them directly without AutoMorph patching or hosting them.
          </div>
        </div>`;
      return;
    }

    listEl.innerHTML = obxState.sources.map(src => {
      const id = String(src.id || '');
      const settings = parseAdditionalSettings(src.additionalSettings);
      const regex = settings.apkFilterRegEx || '';
      const autoArch = Boolean(settings.autoApkFilterByArch);
      const prerelease = Boolean(settings.includePrereleases);
      const sourceLabel = src.overrideSource || 'Auto';
      const confirming = obxState.pendingDeleteId === id;

      return `
        <div class="obx-source-card" data-obx-id="${esc(id)}">
          <div class="obx-source-main">
            <div class="obx-source-title-row">
              <span class="obx-source-name">${esc(src.name || id)}</span>
              <span class="obx-pill obx-pill-source">${esc(sourceLabel)}</span>
              ${prerelease ? '<span class="obx-pill obx-pill-warn">Prerelease</span>' : ''}
              ${autoArch ? '<span class="obx-pill obx-pill-info">Auto-arch</span>' : ''}
            </div>
            <div class="obx-source-id">${esc(id)}</div>
            <a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer" class="obx-source-url">${esc(src.url)}</a>
            <div class="obx-source-filter">
              <span class="material-symbols-rounded" style="font-size: 13px;">filter_alt</span>
              ${regex ? `<code>${esc(regex)}</code>` : '<span style="color: var(--text-dim);">No APK regex filter</span>'}
            </div>
          </div>
          <div class="obx-source-actions">
            ${confirming ? `
              <button type="button" class="btn btn-danger btn-sm obx-btn-confirm-delete" data-obx-id="${esc(id)}">Delete</button>
              <button type="button" class="btn btn-secondary btn-sm obx-btn-cancel-delete">Cancel</button>
            ` : `
              <button type="button" class="btn btn-secondary btn-icon-only btn-sm obx-btn-edit" data-obx-id="${esc(id)}" title="Edit source">
                <span class="material-symbols-rounded" style="font-size: 17px;">edit</span>
              </button>
              <button type="button" class="btn btn-secondary btn-icon-only btn-sm obx-btn-delete" data-obx-id="${esc(id)}" title="Remove source">
                <span class="material-symbols-rounded" style="font-size: 17px; color: var(--color-danger);">delete</span>
              </button>
            `}
          </div>
        </div>`;
    }).join('');

    listEl.querySelectorAll('.obx-btn-edit').forEach(btn => {
      btn.addEventListener('click', () => {
        const entry = obxState.sources.find(s => String(s.id || '') === btn.dataset.obxId);
        if (entry) openWizard(entry);
      });
    });

    listEl.querySelectorAll('.obx-btn-delete').forEach(btn => {
      btn.addEventListener('click', () => {
        obxState.pendingDeleteId = btn.dataset.obxId;
        renderExtrasList();
      });
    });

    listEl.querySelectorAll('.obx-btn-cancel-delete').forEach(btn => {
      btn.addEventListener('click', () => {
        obxState.pendingDeleteId = null;
        renderExtrasList();
      });
    });

    listEl.querySelectorAll('.obx-btn-confirm-delete').forEach(btn => {
      btn.addEventListener('click', () => deleteExtraSource(btn.dataset.obxId));
    });
  }

  async function deleteExtraSource(packageId) {
    try {
      const res = await fetch(`/api/obtainium/extras/${encodeURIComponent(packageId)}`, {
        method: 'DELETE',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      obxState.pendingDeleteId = null;
      obxState.dirty = true;
      toast(`Removed '${packageId}' from non_patched_sources.json`, 'success');
      await loadExtrasList();
    } catch (err) {
      toast('Failed to delete source: ' + err.message, 'error');
    }
  }

  // -------------------------------------------------------------------------
  // Add / Edit GitHub Source Wizard Modal
  // -------------------------------------------------------------------------

  function setElHidden(id, hidden) {
    document.getElementById(id)?.classList.toggle('hidden', hidden);
  }

  function openWizard(existingEntry = null) {
    const modal = document.getElementById('modal-obtainium-extra-wizard');
    if (!modal) return;

    obxState.apkInspectSeq++;
    obxState.apkInspectInFlight = false;
    obxState.inspectData = null;
    obxState.selectedAsset = null;
    obxState.autoRegex = '';
    obxState.autoWarnings = [];
    obxState.regexManualMode = false;
    obxState.regexValid = true;
    obxState.regexError = null;

    const urlInput = document.getElementById('obx-repo-url');
    const preToggle = document.getElementById('obx-include-prereleases');
    const autoArchToggle = document.getElementById('obx-auto-arch');
    const regexInput = document.getElementById('obx-regex-input');
    const idInput = document.getElementById('obx-pkg-id');
    const nameInput = document.getElementById('obx-app-name');
    const authorInput = document.getElementById('obx-app-author');
    const fallbackToggle = document.getElementById('obx-fallback-older');
    const prefIdxInput = document.getElementById('obx-preferred-index');
    const overrideInput = document.getElementById('obx-override-source');
    const titleEl = document.getElementById('obx-wizard-title');
    const fetchStatus = document.getElementById('obx-fetch-status');
    const releaseBanner = document.getElementById('obx-release-banner');

    setElHidden('obx-id-spinner', true);
    setIdStatus('');
    if (fetchStatus) { fetchStatus.textContent = ''; fetchStatus.className = 'obx-inline-status hidden'; }
    if (releaseBanner) { releaseBanner.innerHTML = ''; releaseBanner.classList.add('hidden'); }
    const assetsList = document.getElementById('obx-assets-list');
    if (assetsList) assetsList.innerHTML = '';

    if (existingEntry) {
      const settings = parseAdditionalSettings(existingEntry.additionalSettings);
      obxState.editingOriginalId = String(existingEntry.id || '').trim();
      obxState.editingSavedSettings = settings;
      obxState.idTouched = true;
      obxState.nameTouched = true;
      obxState.authorTouched = true;
      obxState.regexManualMode = true;

      if (titleEl) titleEl.textContent = 'Edit Obtainium Source';
      if (urlInput) urlInput.value = existingEntry.url || '';
      if (preToggle) preToggle.checked = Boolean(settings.includePrereleases);
      if (autoArchToggle) autoArchToggle.checked = Boolean(settings.autoApkFilterByArch);
      if (regexInput) regexInput.value = settings.apkFilterRegEx || '';
      if (idInput) idInput.value = obxState.editingOriginalId;
      if (nameInput) nameInput.value = existingEntry.name || '';
      if (authorInput) authorInput.value = existingEntry.author || '';
      if (fallbackToggle) fallbackToggle.checked = settings.fallbackToOlderReleases !== false;
      if (prefIdxInput) prefIdxInput.value = String(existingEntry.preferredApkIndex ?? 0);
      if (overrideInput) overrideInput.value = existingEntry.overrideSource ?? 'GitHub';

      setElHidden('obx-step-assets', true);
      setElHidden('obx-step-details', false);
      setElHidden('obx-preview-wrap', true);
      setElHidden('obx-advanced-preview-wrap', true);
      const advEl = document.getElementById('obx-advanced-details');
      if (advEl) advEl.open = false;
    } else {
      obxState.editingOriginalId = null;
      obxState.editingSavedSettings = null;
      obxState.idTouched = false;
      obxState.nameTouched = false;
      obxState.authorTouched = false;

      if (titleEl) titleEl.textContent = 'Add GitHub Source to Obtainium';
      if (urlInput) urlInput.value = '';
      if (preToggle) preToggle.checked = false;
      if (autoArchToggle) autoArchToggle.checked = false;
      if (regexInput) regexInput.value = '';
      if (idInput) idInput.value = '';
      if (nameInput) nameInput.value = '';
      if (authorInput) authorInput.value = '';
      if (fallbackToggle) fallbackToggle.checked = true;
      if (prefIdxInput) prefIdxInput.value = '0';
      if (overrideInput) overrideInput.value = 'GitHub';

      setElHidden('obx-step-assets', true);
      setElHidden('obx-step-details', true);
      setElHidden('obx-preview-wrap', true);
      setElHidden('obx-advanced-preview-wrap', true);
      const advEl = document.getElementById('obx-advanced-details');
      if (advEl) advEl.open = false;
    }

    updateSaveButtonState();
    modal.classList.add('open');
    setTimeout(() => urlInput?.focus(), 60);
  }

  function closeWizard() {
    obxState.apkInspectSeq++;
    obxState.apkInspectInFlight = false;
    document.getElementById('modal-obtainium-extra-wizard')?.classList.remove('open');
  }

  function setFetchStatus(text, kind = 'info') {
    const el = document.getElementById('obx-fetch-status');
    if (!el) return;
    if (!text) {
      el.classList.add('hidden');
      el.textContent = '';
      return;
    }
    el.className = `obx-inline-status obx-status-${kind}`;
    el.textContent = text;
    el.classList.remove('hidden');
  }

  function setIdStatus(text, kind = 'muted') {
    const el = document.getElementById('obx-id-status');
    if (!el) return;
    if (!text) {
      el.classList.add('hidden');
      el.textContent = '';
      return;
    }
    el.className = `obx-field-hint obx-hint-${kind}`;
    el.textContent = text;
    el.classList.remove('hidden');
  }

  async function fetchGithubReleases() {
    const urlInput = document.getElementById('obx-repo-url');
    const preToggle = document.getElementById('obx-include-prereleases');
    const fetchBtn = document.getElementById('obx-btn-fetch');
    const url = (urlInput?.value || '').trim();
    const includePrereleases = Boolean(preToggle?.checked);

    if (!url) {
      setFetchStatus('Enter a GitHub repository URL first.', 'error');
      urlInput?.focus();
      return;
    }

    if (fetchBtn) {
      fetchBtn.disabled = true;
      fetchBtn.innerHTML = '<span class="material-symbols-rounded obx-spin" style="font-size: 16px;">sync</span><span>Fetching...</span>';
    }
    setFetchStatus('', 'info');

    try {
      const res = await fetch('/api/obtainium/extras/github/inspect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          url,
          include_prereleases: includePrereleases,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

      obxState.inspectData = data;
      obxState.selectedAsset = null;
      obxState.defaultArch = data.default_arch || obxState.defaultArch;

      // Normalize displayed repo URL and pre-fill author & name from URL immediately.
      if (urlInput && data.repo?.url) urlInput.value = data.repo.url;
      const authorInput = document.getElementById('obx-app-author');
      const nameInput = document.getElementById('obx-app-name');
      if (authorInput && (!obxState.authorTouched || !authorInput.value.trim())) {
        authorInput.value = data.repo?.owner || '';
      }
      if (nameInput && (!obxState.nameTouched || !nameInput.value.trim())) {
        nameInput.value = data.repo?.name || '';
      }

      const latest = data.latest_release;
      const prev = (data.previous_releases || [])[0] || null;
      const banner = document.getElementById('obx-release-banner');
      if (banner && latest) {
        const dateStr = formatShortDate(latest.published_at);
        const prevText = prev
          ? `Sanity check release: <code>${esc(prev.tag_name)}</code>${prev.prerelease ? ' (pre)' : ''}`
          : 'No previous release available for sanity check';
        banner.innerHTML = `
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <span class="material-symbols-rounded" style="color: var(--color-success); font-size: 18px;">check_circle</span>
            <strong>${esc(data.repo.slug)}</strong>
            <span class="obx-pill obx-pill-source">${esc(latest.tag_name)}</span>
            ${latest.prerelease ? '<span class="obx-pill obx-pill-warn">Prerelease</span>' : ''}
            ${dateStr ? `<span style="color: var(--text-dim); font-size: 0.78rem;">${esc(dateStr)}</span>` : ''}
          </div>
          <div style="font-size: 0.78rem; color: var(--text-muted); margin-top: 4px;">
            ${latest.assets.length} APK asset${latest.assets.length === 1 ? '' : 's'} &middot; ${prevText}
          </div>`;
        banner.classList.remove('hidden');
      }

      renderAssetsList(latest?.assets || []);
      setElHidden('obx-step-assets', false);
      setElHidden('obx-step-details', false);
      setElHidden('obx-preview-wrap', false);
      setElHidden('obx-advanced-preview-wrap', false);

      // Keep existing regex live-evaluated in Edit mode if user re-fetched.
      if (obxState.editingOriginalId && obxState.regexManualMode) {
        renderLivePreview();
      } else if ((latest?.assets || []).length === 1) {
        // Single-APK repo: select it automatically to trigger ID detection and clear regex.
        selectAsset(latest.assets[0]);
      } else {
        renderLivePreview();
      }

      updateSaveButtonState();
    } catch (err) {
      setFetchStatus(err.message, 'error');
    } finally {
      if (fetchBtn) {
        fetchBtn.disabled = false;
        fetchBtn.innerHTML = '<span class="material-symbols-rounded" style="font-size: 16px;">cloud_download</span><span>Fetch Releases</span>';
      }
    }
  }

  function renderAssetsList(assets) {
    const container = document.getElementById('obx-assets-list');
    if (!container) return;

    container.innerHTML = assets.map((asset, idx) => {
      const isSelected = obxState.selectedAsset && obxState.selectedAsset.name === asset.name;
      return `
        <button type="button" class="obx-asset-row ${isSelected ? 'selected' : ''}" data-asset-idx="${idx}">
          <span class="material-symbols-rounded obx-asset-radio" style="font-size: 18px;">
            ${isSelected ? 'radio_button_checked' : 'radio_button_unchecked'}
          </span>
          <span class="obx-asset-name">${esc(asset.name)}</span>
          <span class="obx-asset-meta">
            ${asset.arch ? `<span class="obx-pill obx-pill-muted">${esc(asset.arch)}</span>` : ''}
            ${asset.recommended ? `<span class="obx-pill obx-pill-success">Recommended</span>` : ''}
            <span class="obx-asset-size">${esc(formatSize(asset.size))}</span>
          </span>
        </button>`;
    }).join('');

    container.querySelectorAll('.obx-asset-row').forEach(btn => {
      btn.addEventListener('click', () => {
        const asset = assets[Number(btn.dataset.assetIdx)];
        if (asset) selectAsset(asset);
      });
    });
  }

  async function selectAsset(asset) {
    obxState.selectedAsset = asset;
    obxState.regexManualMode = false;
    if (obxState.inspectData?.latest_release?.assets) {
      renderAssetsList(obxState.inspectData.latest_release.assets);
    }

    setElHidden('obx-step-details', false);
    setElHidden('obx-preview-wrap', false);
    setElHidden('obx-advanced-preview-wrap', false);

    // Run regex generation + APK package ID detection in parallel.
    await Promise.all([
      generateRegexFromBackend(),
      !obxState.idTouched ? autoInspectApk(asset) : Promise.resolve(),
    ]);
  }

  async function generateRegexFromBackend() {
    if (!obxState.inspectData || !obxState.selectedAsset) return;
    const latestAssets = (obxState.inspectData.latest_release?.assets || []).map(a => a.name);
    const previousReleases = obxState.inspectData.previous_releases || [];
    const autoMatchArch = Boolean(document.getElementById('obx-auto-arch')?.checked);
    const regexInput = document.getElementById('obx-regex-input');

    try {
      const res = await fetch('/api/obtainium/extras/regex/suggest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          selected_asset: obxState.selectedAsset.name,
          latest_assets: latestAssets,
          previous_releases: previousReleases,
          auto_match_arch: autoMatchArch,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

      obxState.autoRegex = data.regex ?? '';
      obxState.autoWarnings = Array.isArray(data.warnings) ? data.warnings : [];
      if (regexInput) regexInput.value = obxState.autoRegex;
      renderLivePreview(data.warnings || []);
    } catch (err) {
      toast('Could not generate regex: ' + err.message, 'error');
    }
  }

  async function autoInspectApk(asset) {
    if (!asset?.download_url) return;
    const mySeq = ++obxState.apkInspectSeq;
    obxState.apkInspectInFlight = true;
    setElHidden('obx-id-spinner', false);
    setIdStatus('Detecting Android package ID from selected APK…', 'muted');
    updateSaveButtonState();

    try {
      const res = await fetch('/api/obtainium/extras/inspect-apk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ download_url: asset.download_url }),
      });
      const data = await res.json().catch(() => ({}));
      if (mySeq !== obxState.apkInspectSeq) return; // superseded by newer click
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

      const idInput = document.getElementById('obx-pkg-id');
      if (idInput && !obxState.idTouched && data.package_id) {
        idInput.value = data.package_id;
        setIdStatus('Detected package ID from APK.', 'success');
      } else {
        setIdStatus('', 'muted');
      }
    } catch (err) {
      if (mySeq !== obxState.apkInspectSeq) return;
      setIdStatus(`Auto-detect failed (${err.message}). Enter Package ID manually.`, 'warn');
    } finally {
      if (mySeq === obxState.apkInspectSeq) {
        obxState.apkInspectInFlight = false;
        setElHidden('obx-id-spinner', true);
        updateSaveButtonState();
      }
    }
  }

  function renderSummaryRow(el, label, tag, res, isPrevious) {
    if (!el) return;
    if (!res) {
      el.className = 'obx-summary-row obx-sum-muted';
      el.innerHTML = `
        <span class="material-symbols-rounded obx-sum-icon">remove_circle_outline</span>
        <div class="obx-sum-text">
          <strong>${esc(label)}</strong>
          <span>No previous release available to check.</span>
        </div>`;
      return;
    }

    let cls = 'obx-sum-ok';
    let icon = 'check_box';
    let detail = '';
    if (res.status === 'invalid') {
      cls = 'obx-sum-fail';
      icon = 'error';
      detail = res.error || 'Invalid filter pattern in Advanced Settings.';
    } else if (res.status === 'broken') {
      cls = 'obx-sum-fail';
      icon = 'cancel';
      detail = `No matching APK found in ${tag} — open Advanced Settings to adjust.`;
    } else if (res.status === 'ambiguous') {
      cls = 'obx-sum-warn';
      icon = 'warning';
      detail = `Matched ${res.matched.length} of ${res.total} APKs in ${tag} — open Advanced Settings to inspect.`;
    } else if (res.matched.length === 1) {
      detail = `Matched <code>${esc(res.matched[0])}</code>`;
    } else {
      detail = `Matched ${res.matched.length} architecture builds`;
    }

    el.className = `obx-summary-row ${cls}`;
    el.innerHTML = `
      <span class="material-symbols-rounded obx-sum-icon">${icon}</span>
      <div class="obx-sum-text">
        <strong>${esc(label)} ${tag ? `<code>${esc(tag)}</code>` : ''}</strong>
        <span>${detail}</span>
      </div>`;
  }

  function renderLivePreview(extraWarnings = null) {
    const regexInput = document.getElementById('obx-regex-input');
    const warnEl = document.getElementById('obx-regex-warnings');
    const latestEl = document.getElementById('obx-latest-preview');
    const prevEl = document.getElementById('obx-prev-preview');
    const sumLatestEl = document.getElementById('obx-summary-latest');
    const sumPrevEl = document.getElementById('obx-summary-prev');
    const autoMatchArch = Boolean(document.getElementById('obx-auto-arch')?.checked);
    const pattern = regexInput?.value ?? '';

    const validation = validateRegexClient(pattern);
    obxState.regexValid = !validation.error;
    obxState.regexError = validation.error;

    const warnings = extraWarnings !== null ? extraWarnings : obxState.autoWarnings;
    if (warnEl) {
      const msgs = [];
      if (validation.error) {
        msgs.push(`<div class="obx-warn-item obx-warn-error"><span class="material-symbols-rounded" style="font-size: 15px;">error</span><span>${esc(validation.error)}</span></div>`);
      }
      warnings.forEach(w => {
        msgs.push(`<div class="obx-warn-item"><span class="material-symbols-rounded" style="font-size: 15px;">warning</span><span>${esc(w)}</span></div>`);
      });
      warnEl.innerHTML = msgs.join('');
      warnEl.classList.toggle('hidden', msgs.length === 0);
    }

    if (!obxState.inspectData) {
      updateSaveButtonState();
      return;
    }

    const latestTag = obxState.inspectData.latest_release.tag_name;
    const latestAssets = (obxState.inspectData.latest_release?.assets || []).map(a => a.name);
    const latestRes = evaluateAssetsClient(pattern, latestAssets, autoMatchArch);
    const latestBadge = statusBadgeHtml(latestRes);

    renderSummaryRow(sumLatestEl, 'Current release', latestTag, latestRes, false);

    if (latestEl) {
      latestEl.innerHTML = `
        <div class="obx-preview-header">
          <span>Latest: <code>${esc(latestTag)}</code></span>
          ${latestBadge}
        </div>
        <div class="obx-match-list">
          ${latestAssets.map(name => {
            const isMatch = latestRes.matched.includes(name);
            return `<div class="obx-match-row ${isMatch ? 'matched' : ''}">
              <span class="material-symbols-rounded" style="font-size: 15px;">${isMatch ? 'check_circle' : 'cancel'}</span>
              <span>${esc(name)}</span>
            </div>`;
          }).join('')}
        </div>`;
    }

    const prevRelease = (obxState.inspectData.previous_releases || [])[0];
    if (!prevRelease) {
      renderSummaryRow(sumPrevEl, 'Previous release', '', null, true);
    } else {
      const prevAssets = (prevRelease.assets || []).map(a => a.name);
      const prevRes = evaluateAssetsClient(pattern, prevAssets, autoMatchArch);
      renderSummaryRow(sumPrevEl, 'Previous release', prevRelease.tag_name, prevRes, true);
    }

    if (prevEl) {
      if (!prevRelease) {
        prevEl.innerHTML = `<div class="obx-preview-header"><span>Previous release sanity check</span><span class="obx-pill obx-pill-muted">N/A</span></div><div style="font-size: 0.78rem; color: var(--text-dim);">Only 1 release found in this repository.</div>`;
      } else {
        const prevAssets = (prevRelease.assets || []).map(a => a.name);
        const prevRes = evaluateAssetsClient(pattern, prevAssets, autoMatchArch);
        prevEl.innerHTML = `
          <div class="obx-preview-header">
            <span>Previous: <code>${esc(prevRelease.tag_name)}</code>${prevRelease.prerelease ? ' <span class="obx-pill obx-pill-warn">Pre</span>' : ''}</span>
            ${statusBadgeHtml(prevRes)}
          </div>
          ${prevRes.matched.length
            ? `<div class="obx-match-list">${prevRes.matched.map(n => `<div class="obx-match-row matched"><span class="material-symbols-rounded" style="font-size: 15px;">check_circle</span><span>${esc(n)}</span></div>`).join('')}</div>`
            : `<div style="font-size: 0.78rem; color: #fca5a5;">0 assets matched in ${esc(prevRelease.tag_name)} — this filter may break on future releases.</div>`}`;
      }
    }

    updateSaveButtonState();
  }

  function statusBadgeHtml(res) {
    if (res.status === 'invalid') return '<span class="obx-pill obx-pill-danger">Invalid regex</span>';
    if (res.status === 'broken') return '<span class="obx-pill obx-pill-danger">0 matches</span>';
    if (res.status === 'ambiguous') return `<span class="obx-pill obx-pill-warn">${res.matched.length}/${res.total} matched</span>`;
    return `<span class="obx-pill obx-pill-success">OK &middot; ${res.matched.length}/${res.total}</span>`;
  }

  function updateSaveButtonState() {
    const saveBtn = document.getElementById('obx-btn-save');
    if (!saveBtn) return;
    const idVal = (document.getElementById('obx-pkg-id')?.value || '').trim();
    const urlVal = (document.getElementById('obx-repo-url')?.value || '').trim();
    const validId = Boolean(idVal) && !/\s/.test(idVal);
    const validUrl = /^https?:\/\/.+/i.test(urlVal);
    saveBtn.disabled = !validId || !validUrl || !obxState.regexValid || obxState.apkInspectInFlight;
  }

  async function saveWizardSource() {
    const idVal = (document.getElementById('obx-pkg-id')?.value || '').trim();
    const nameVal = (document.getElementById('obx-app-name')?.value || '').trim();
    const authorVal = (document.getElementById('obx-app-author')?.value || '').trim();
    const urlVal = (document.getElementById('obx-repo-url')?.value || '').trim();
    const overrideVal = (document.getElementById('obx-override-source')?.value || '').trim() || null;
    const prefIdxVal = parseInt(document.getElementById('obx-preferred-index')?.value || '0', 10);
    const regexVal = document.getElementById('obx-regex-input')?.value ?? '';
    const includePre = Boolean(document.getElementById('obx-include-prereleases')?.checked);
    const autoArch = Boolean(document.getElementById('obx-auto-arch')?.checked);
    const fallbackOlder = Boolean(document.getElementById('obx-fallback-older')?.checked);

    const settings = { ...(obxState.editingSavedSettings || {}) };
    settings.includePrereleases = includePre;
    settings.fallbackToOlderReleases = fallbackOlder;
    settings.autoApkFilterByArch = autoArch;
    if (regexVal) {
      settings.apkFilterRegEx = regexVal;
    } else {
      delete settings.apkFilterRegEx;
    }

    const payload = {
      id: idVal,
      name: nameVal,
      author: authorVal,
      url: urlVal,
      latestVersion: '',
      preferredApkIndex: Number.isFinite(prefIdxVal) ? prefIdxVal : 0,
      overrideSource: overrideVal,
      additionalSettings: JSON.stringify(settings),
      apkUrls: '[]',
    };

    const saveBtn = document.getElementById('obx-btn-save');
    if (saveBtn) saveBtn.disabled = true;

    try {
      const isEdit = Boolean(obxState.editingOriginalId);
      const endpoint = isEdit
        ? `/api/obtainium/extras/${encodeURIComponent(obxState.editingOriginalId)}`
        : '/api/obtainium/extras';
      const res = await fetch(endpoint, {
        method: isEdit ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

      obxState.dirty = true;
      toast(isEdit ? `Updated '${idVal}'` : `Added '${idVal}' to extra sources`, 'success');
      closeWizard();
      await loadExtrasList();
    } catch (err) {
      toast('Failed to save source: ' + err.message, 'error');
      updateSaveButtonState();
    }
  }

  // -------------------------------------------------------------------------
  // Event Binding & Public API
  // -------------------------------------------------------------------------

  function init() {
    // Sub-tabs inside #modal-obtainium
    document.querySelectorAll('.obx-subtab-btn').forEach(btn => {
      btn.addEventListener('click', () => switchSubTab(btn.dataset.obxTab));
    });

    // Extra Sources pane actions
    document.getElementById('obx-btn-open-wizard')?.addEventListener('click', () => openWizard(null));

    // Wizard modal controls
    document.getElementById('obx-wizard-close-x')?.addEventListener('click', closeWizard);
    document.getElementById('obx-btn-cancel')?.addEventListener('click', closeWizard);
    document.getElementById('modal-obtainium-extra-wizard')?.addEventListener('click', e => {
      if (e.target.id === 'modal-obtainium-extra-wizard') closeWizard();
    });
    document.getElementById('obx-btn-fetch')?.addEventListener('click', fetchGithubReleases);
    document.getElementById('obx-repo-url')?.addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        fetchGithubReleases();
      }
    });
    document.getElementById('obx-repo-url')?.addEventListener('input', updateSaveButtonState);
    document.getElementById('obx-include-prereleases')?.addEventListener('change', () => {
      if (obxState.inspectData) fetchGithubReleases();
    });
    document.getElementById('obx-auto-arch')?.addEventListener('change', () => {
      if (obxState.selectedAsset && !obxState.regexManualMode) {
        generateRegexFromBackend();
      } else {
        renderLivePreview();
      }
    });
    document.getElementById('obx-regex-input')?.addEventListener('input', () => {
      obxState.regexManualMode = true;
      renderLivePreview([]);
    });
    document.getElementById('obx-btn-reset-regex')?.addEventListener('click', () => {
      obxState.regexManualMode = false;
      if (obxState.selectedAsset) {
        generateRegexFromBackend();
      } else {
        const input = document.getElementById('obx-regex-input');
        if (input) input.value = '';
        renderLivePreview([]);
      }
    });
    document.getElementById('obx-pkg-id')?.addEventListener('input', () => {
      obxState.idTouched = true;
      updateSaveButtonState();
    });
    document.getElementById('obx-app-name')?.addEventListener('input', () => {
      obxState.nameTouched = true;
    });
    document.getElementById('obx-app-author')?.addEventListener('input', () => {
      obxState.authorTouched = true;
    });
    document.getElementById('obx-btn-save')?.addEventListener('click', saveWizardSource);
  }

  window.obtainiumExtras = {
    init,
    loadExtrasList,
    switchSubTab,
    getExtraIds: () => new Set(obxState.sources.map(s => String(s.id || '').trim()).filter(Boolean)),
    getCount: () => obxState.sources.length,
    onModalOpen: async () => {
      obxState.pendingDeleteId = null;
      await loadExtrasList();
      if (obxState.activeSubTab !== 'sync') {
        switchSubTab('sync');
      }
    },
  };
})();
