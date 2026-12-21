import { filtersFor, installSearchTools } from './search-tools.js';

(() => {
  'use strict';

  const I18N = {
    en: {
      savedSearches: 'Saved searches', saveSearch: 'Save search', searchName: 'Search name',
      saveHint: 'Keep the query, filters and sort order in this library. Results update as files change.',
      removeSearch: (name) => 'Remove ' + name,
      confirmRemove: (name) => 'Remove “' + name + '” from saved searches? Your documents will stay in place.',
      searchSaved: (name) => 'Saved “' + name + '”', duplicateName: 'Choose a different name. This one is already in use.',
      nameRequired: 'Enter a name for this search.',
      dateFilter: 'Date modified', fromDate: 'From', toDate: 'Through', clearDates: 'Clear dates',
      dateHint: 'Includes both dates in local time. Leave either field blank for an open range.',
      invalidRange: 'The end date must be on or after the start date.',
      cancel: 'Cancel', apply: 'Apply', searchKey: 'Search', browseKey: 'Browse results',
      pageTitle: 'DocVault · Local Document Vault',
      brandSub: 'Local Document Vault',
      loading: 'Loading',
      ready: 'Ready',
      searchPlaceholder: 'Search PDF, Word, Excel, PPT, Markdown body or filename (press / to focus)',
      syncIndex: 'Sync Index',
      scanNowTitle: 'Run an immediate incremental scan across all mounted folders',
      manageFolders: 'Mounts',
      themeTitle: 'Toggle light/dark theme',
      allDocs: 'All Documents',
      starred: 'Starred',
      categories: 'Categories',
      formats: 'Formats',
      mounts: 'Mounted Folders',
      tags: 'Tags',
      sortLabel: 'Sort by',
      sortRecent: 'Recently Modified',
      sortRelevance: 'Relevance',
      sortName: 'Filename A–Z',
      sortSize: 'Largest First',
      sortOldest: 'Oldest Modified',
      prevPage: 'Previous',
      nextPage: 'Next',
      emptyHeading: 'Select a document to start reading',
      emptyDesc: 'Supports Markdown rendering, native embedded PDF viewing, multi-sheet Excel previews, PPT slide outlines, and one-click local app launch.',
      starTitle: 'Toggle star',
      openExternal: 'Open in App',
      revealFolder: 'Reveal Folder',
      categoryLabel: 'Category',
      addTagPlaceholder: '+ Add tag & Enter',
      pdfEmbed: 'Embedded PDF',
      pdfText: 'Extracted Text',
      pdfHit: (n) => 'Match on page ' + n,
      pdfHits: 'Jump to a matching page',
      pdfAll: 'All pages',
      mountsDialogTitle: 'Manage Mounted Folders (Read-Only)',
      mountsDialogDesc: 'All mounted folders are scanned strictly read-only — original files are never moved or modified. Background sync checks for changes every 90 seconds.',
      addMountHeading: 'Add Folder Mount',
      mountNamePlaceholder: 'Display name (e.g. Research)',
      mountPathPlaceholder: '/path/to/your/documents',
      aiExcludeLabel: 'Exclude from AI classification exports (privacy lock)',
      addAndScan: 'Add & Scan',
      totalBadge: (n) => `${n} docs`,
      listMetaMatches: (n) => `${n} matching doc(s)`,
      listMetaTotal: (n) => `${n} document(s)`,
      scanningProgress: (d, t) => `Scanning ${d}/${t}`,
      syncing: 'Syncing index…',
      syncError: 'Sync error',
      incompleteScan: (m) => `Incomplete scan (index preserved): ${m}`,
      syncedAt: (hhmm) => `Synced ${hhmm}`,
      autoSyncIdle: 'Auto-sync active',
      filterStarred: 'Starred',
      filterCategory: (v) => `Category: ${v}`,
      filterMount: (v) => `Folder: ${v}`,
      filterFmt: (v) => `Format: ${v}`,
      filterTag: (v) => `Tag: #${v}`,
      filterQuery: (v) => `Search: "${v}"`,
      loadListFailed: (m) => `Failed to load documents: ${m}`,
      emptySearch: 'No documents match your query. Try shorter keywords or clear active filters.',
      emptyFilter: 'No documents in this view. Click "Mounts" to add a local folder.',
      loadingPreview: 'Loading document preview…',
      previewFailed: (m) => `Failed to load preview: ${m}`,
      noSubcat: 'General',
      modifiedAt: (d) => `Modified ${d}`,
      pagesUnit: (n) => `${n} pages/sheets`,
      removeTagTitle: (t) => `Remove tag ${t}`,
      missingOnDisk: 'This file is no longer found on disk. Click "Sync Index" to clean up stale entries.',
      emptySheet: 'This worksheet is empty.',
      slideTitle: (p) => `Slide ${p}`,
      emptySlide: '(No text content on this slide)',
      legacyHeading: (ext) => `Legacy binary format (${ext})`,
      legacyDesc: 'Legacy binary Office files cannot be rendered directly in the browser. Click "Open in App" above to view or edit locally.',
      noTextExtracted: '(No displayable text extracted)',
      mountEnabled: 'Enabled',
      mountDisabled: 'Disabled',
      mountRemove: 'Remove',
      mountAiExcluded: 'AI Excluded',
      mountAiAllowed: 'AI Allowed',
      mountPrivateBadge: 'AI Private',
      noMountsYet: 'No folders mounted yet. Add a folder below to start indexing.',
      toastMountDisabled: 'Folder disabled — syncing index',
      toastMountEnabled: 'Folder enabled — syncing index',
      toastMountRemoved: 'Mount removed (original folder untouched)',
      toastMountAdded: 'Folder mounted — indexing in background',
      toastAiUpdated: 'Updated AI privacy setting',
      toastStarAdded: 'Added to Starred',
      toastStarRemoved: 'Removed from Starred',
      toastCategoryUpdated: (n) => `Category updated to "${n}"`,
      toastOpenedExternal: 'Opened with default system app',
      toastScanTriggered: 'Background incremental scan triggered',
      requestFailed: (s) => `Request failed (${s})`,
    },
    zh: {
      savedSearches: '已保存的搜索', saveSearch: '保存搜索', searchName: '搜索名称',
      saveHint: '将关键词、筛选条件和排序保存在当前文档库中。再次打开时会显示最新结果。',
      removeSearch: (name) => '移除「' + name + '」',
      confirmRemove: (name) => '移除已保存的搜索「' + name + '」？文档会保留在原处。',
      searchSaved: (name) => '已保存「' + name + '」', duplicateName: '已有同名搜索，请换一个名称。',
      nameRequired: '请填写搜索名称。',
      dateFilter: '修改日期', fromDate: '起始日期', toDate: '截止日期', clearDates: '清除日期',
      dateHint: '按本地时间筛选，包含起止日期当天。任一端留空表示不限。',
      invalidRange: '截止日期不能早于起始日期。',
      cancel: '取消', apply: '应用', searchKey: '搜索', browseKey: '切换文档',
      pageTitle: 'DocVault · 本地文档知识库',
      brandSub: '本地全格式文档库',
      loading: '加载中',
      ready: '就绪',
      searchPlaceholder: '搜索 PDF、Word、Excel、PPT、Markdown 正文或文件名（按 / 聚焦）',
      syncIndex: '同步索引',
      scanNowTitle: '立即增量扫描所有挂载目录的新增、修改和删除文件',
      manageFolders: '管理目录',
      themeTitle: '切换浅色/深色主题',
      allDocs: '全部文档',
      starred: '星标收藏',
      categories: '智能分类',
      formats: '文档格式',
      mounts: '挂载目录',
      tags: '自定义标签',
      sortLabel: '排序方式',
      sortRecent: '最近修改',
      sortRelevance: '搜索相关度',
      sortName: '文件名 A–Z',
      sortSize: '体积从大到小',
      sortOldest: '最早修改',
      prevPage: '上一页',
      nextPage: '下一页',
      emptyHeading: '从左侧选择一份文档开始阅读',
      emptyDesc: '支持 Markdown 排版渲染、PDF 原生内嵌阅读、Excel 多表预览、PPT 分页大纲，以及一键调用本机应用打开。',
      starTitle: '收藏或取消星标',
      openExternal: '默认程序打开',
      revealFolder: '定位文件夹',
      categoryLabel: '分类',
      addTagPlaceholder: '+ 添加标签后回车',
      pdfEmbed: 'PDF 原生阅读',
      pdfText: '已提取正文',
      pdfHit: (n) => '命中第 ' + n + ' 页',
      pdfHits: '跳转到命中页',
      pdfAll: '全部页',
      mountsDialogTitle: '管理挂载目录（只读原地索引）',
      mountsDialogDesc: '所有目录均为只读扫描，绝不移动或修改原文件；系统每 90 秒后台自动增量更新变更文档。',
      addMountHeading: '新增挂载目录',
      mountNamePlaceholder: '显示名称（如：研究资料）',
      mountPathPlaceholder: '/path/to/your/documents',
      aiExcludeLabel: '禁止参与 AI 分类导出（隐私排除）',
      addAndScan: '添加并扫描',
      totalBadge: (n) => `${n} 份`,
      listMetaMatches: (n) => `命中 ${n} 份文档`,
      listMetaTotal: (n) => `共 ${n} 份文档`,
      scanningProgress: (d, t) => `扫描中 ${d}/${t}`,
      syncing: '正在同步索引…',
      syncError: '同步异常',
      incompleteScan: (m) => `扫描不完整，已保留索引：${m}`,
      syncedAt: (hhmm) => `已同步 ${hhmm}`,
      autoSyncIdle: '后台自动同步中',
      filterStarred: '星标收藏',
      filterCategory: (v) => `分类：${v}`,
      filterMount: (v) => `目录：${v}`,
      filterFmt: (v) => `格式：${v}`,
      filterTag: (v) => `标签：#${v}`,
      filterQuery: (v) => `搜索：“${v}”`,
      loadListFailed: (m) => `加载文档列表失败：${m}`,
      emptySearch: '没有匹配该关键词的文档，可尝试缩短关键词或清除筛选条件。',
      emptyFilter: '当前视图下暂无文档，可点击右上角「管理目录」添加本地文件夹。',
      loadingPreview: '正在加载文档预览…',
      previewFailed: (m) => `预览加载失败：${m}`,
      noSubcat: '通用',
      modifiedAt: (d) => `修改于 ${d}`,
      pagesUnit: (n) => `${n} 页/表`,
      removeTagTitle: (t) => `移除标签 ${t}`,
      missingOnDisk: '磁盘上已找不到该文件，可点击右上角「同步索引」清理失效条目。',
      emptySheet: '该工作表为空。',
      slideTitle: (p) => `第 ${p} 页`,
      emptySlide: '（本页无文本内容）',
      legacyHeading: (ext) => `旧版二进制格式（${ext}）`,
      legacyDesc: '旧版二进制 Office 文档不支持在浏览器内直接排版，点击上方「默认程序打开」可用本机应用查看与编辑。',
      noTextExtracted: '（未提取到可显示文本）',
      mountEnabled: '已启用',
      mountDisabled: '已停用',
      mountRemove: '移除',
      mountAiExcluded: 'AI 排除',
      mountAiAllowed: '允许 AI',
      mountPrivateBadge: 'AI 隐私锁',
      noMountsYet: '暂未挂载目录，请在下方添加需要索引的本地文件夹。',
      toastMountDisabled: '已停用该目录并触发同步',
      toastMountEnabled: '已启用该目录并触发同步',
      toastMountRemoved: '已移除挂载入口（原文件夹不受影响）',
      toastMountAdded: '已挂载目录，正在后台建立索引',
      toastAiUpdated: '已更新 AI 隐私设置',
      toastStarAdded: '已加入星标收藏',
      toastStarRemoved: '已取消星标',
      toastCategoryUpdated: (n) => `已调整分类为「${n}」`,
      toastOpenedExternal: '已调用系统默认程序打开',
      toastScanTriggered: '已触发后台增量同步',
      requestFailed: (s) => `请求失败 (${s})`,
    },
  };

  let currentLang = localStorage.getItem('docvault_lang') === 'zh' ? 'zh' : 'en';

  function t(key, ...args) {
    const dict = I18N[currentLang] || I18N.en;
    const val = dict[key] !== undefined ? dict[key] : I18N.en[key];
    return typeof val === 'function' ? val(...args) : val;
  }

  function applyStaticI18n() {
    document.documentElement.lang = currentLang === 'zh' ? 'zh-CN' : 'en';
    document.title = t('pageTitle');
    for (const el of document.querySelectorAll('[data-i18n]')) {
      el.textContent = t(el.dataset.i18n);
    }
    for (const el of document.querySelectorAll('[data-i18n-placeholder]')) {
      el.placeholder = t(el.dataset.i18nPlaceholder);
    }
    for (const el of document.querySelectorAll('[data-i18n-title]')) {
      el.title = t(el.dataset.i18nTitle);
    }
    $('btnLang').textContent = currentLang === 'zh' ? 'EN' : '中文';
  }

  const state = {
    overview: null,
    q: '',
    modifiedFrom: '',
    modifiedTo: '',
    category: '',
    mountId: '',
    fmt: '',
    tag: '',
    starred: false,
    sort: 'mtime_desc',
    page: 1,
    pageSize: 50,
    total: 0,
    items: [],
    selectedId: null,
    currentDoc: null,
    pdfView: 'embed',
    activeSheetIdx: 0,
    indexerRunning: false,
    lastScanAt: '',
    lastIndexer: null,
  };

  let listRequestSeq = 0;
  let listAbortCtrl = null;
  let docRequestSeq = 0;
  let docAbortCtrl = null;
  let statusPollInFlight = false;

  const $ = (id) => document.getElementById(id);

  const SAFE_HTML_ELEMENTS = [
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr',
    'ul', 'ol', 'li', 'blockquote', 'pre', 'code', 'strong', 'em', 'b', 'i', 'del', 's',
    'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a', 'span', 'div', 'mark', 'dl', 'dt', 'dd',
  ];
  const SAFE_HTML_ATTRS = ['href', 'title', 'class', 'colspan', 'rowspan'];
  const SAFE_EL_SET = new Set(SAFE_HTML_ELEMENTS);
  const SAFE_ATTR_SET = new Set(SAFE_HTML_ATTRS);

  /**
   * Sanitize rendered HTML before injecting into DOM via strict DOMParser whitelist rebuild.
   * Ensures cross-browser consistency and enforces safe external link attributes.
   */
  function safeSetHTML(el, html, query) {
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    const frag = document.createDocumentFragment();
    function cloneSafe(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        return query ? buildHighlightedFragment(node.textContent, query) : document.createTextNode(node.textContent);
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return null;
      const tag = node.tagName.toLowerCase();
      if (!SAFE_EL_SET.has(tag)) {
        return null;
      }
      const clean = document.createElement(tag);
      for (const attr of Array.from(node.attributes)) {
        const name = attr.name.toLowerCase();
        if (!SAFE_ATTR_SET.has(name)) continue;
        if (name === 'href') {
          const val = (attr.value || '').trim();
          if (/^(https?:|mailto:|#)/i.test(val)) {
            clean.setAttribute('href', val);
            clean.setAttribute('rel', 'noopener noreferrer');
            clean.setAttribute('target', '_blank');
          }
        } else {
          clean.setAttribute(name, attr.value);
        }
      }
      for (const child of Array.from(node.childNodes)) {
        const c = cloneSafe(child);
        if (c) clean.appendChild(c);
      }
      return clean;
    }
    for (const child of Array.from(parsed.body.childNodes)) {
      const c = cloneSafe(child);
      if (c) frag.appendChild(c);
    }
    el.replaceChildren(frag);
  }

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    let v = bytes;
    let i = 0;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i += 1;
    }
    return `${v >= 10 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
  }

  function formatDate(ts) {
    if (!ts) return '';
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  let lastQuery;
  let lastPattern;
  function highlightPattern(query) {
    if (query === lastQuery) return lastPattern;
    const terms = [...new Set(query.trim().split(/\s+/).filter(Boolean))];
    const escaped = terms.map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    lastPattern = escaped.length ? new RegExp(`(${escaped.join('|')})`, 'gi') : null;
    lastQuery = query;
    return lastPattern;
  }

  function buildHighlightedFragment(text, query) {
    const frag = document.createDocumentFragment();
    if (!text) return frag;
    const re = highlightPattern(query);
    if (!re) {
      frag.appendChild(document.createTextNode(text));
      return frag;
    }
    const parts = text.split(re);
    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i];
      if (!part) continue;
      if (i % 2 === 1) {
        const mk = document.createElement('mark');
        mk.textContent = part;
        frag.appendChild(mk);
      } else {
        frag.appendChild(document.createTextNode(part));
      }
    }
    return frag;
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $('toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 2600);
  }

  async function api(url, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    if (opts.method && opts.method !== 'GET') {
      headers['X-DocVault-Request'] = '1';
      if (opts.body && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json';
      }
    }
    const res = await fetch(url, { ...opts, headers });
    if (!res.ok) {
      let detail = t('requestFailed', res.status);
      try {
        const j = await res.json();
        if (j && j.detail) detail = j.detail;
      } catch (_) {}
      const error = new Error(detail);
      error.status = res.status;
      throw error;
    }
    return res.json();
  }

  async function loadOverview() {
    const data = await api('/api/overview');
    state.overview = data;
    state.indexerRunning = !!(data.indexer && data.indexer.running);
    state.lastIndexer = data.indexer || null;
    if (data.lastScanAt) state.lastScanAt = data.lastScanAt;
    renderSidebar();
    updateSyncStatus(data.indexer, data.lastScanAt);
  }

  function updateSyncStatus(indexer, lastScanAt) {
    const pill = $('syncStatus');
    if (!indexer) return;
    state.lastIndexer = indexer;
    if (indexer.running) {
      const p = indexer.progress || {};
      pill.textContent = p.total ? t('scanningProgress', p.done, p.total) : t('syncing');
    } else if (indexer.lastError) {
      pill.textContent = t('syncError');
    } else if (indexer.lastStats?.incomplete_mounts?.length) {
      pill.textContent = t('incompleteScan', indexer.lastStats.incomplete_mounts.join(', '));
    } else if (lastScanAt) {
      pill.textContent = t('syncedAt', lastScanAt.slice(11, 16));
    } else {
      pill.textContent = t('autoSyncIdle');
    }
  }

  function renderSidebar() {
    const ov = state.overview;
    if (!ov) return;
    $('totalBadge').textContent = t('totalBadge', ov.total);
    $('countAll').textContent = String(ov.total);
    $('countStarred').textContent = String(ov.starred);

    const isAll = !state.category && !state.mountId && !state.fmt && !state.tag && !state.starred
      && !state.modifiedFrom && !state.modifiedTo;
    $('navAll').classList.toggle('active', isAll);
    $('navStarred').classList.toggle('active', state.starred);

    const catBox = $('categoryList');
    catBox.replaceChildren();
    for (const c of ov.categories) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'nav-item' + (state.category === c.id ? ' active' : '');
      btn.title = c.desc || c.name;
      const left = document.createElement('span');
      left.className = 'nav-left';
      const label = document.createElement('span');
      label.textContent = c.name;
      left.appendChild(label);
      const cnt = document.createElement('span');
      cnt.className = 'count';
      cnt.textContent = String(c.count);
      btn.append(left, cnt);
      btn.addEventListener('click', () => {
        state.category = state.category === c.id ? '' : c.id;
        state.starred = false;
        state.page = 1;
        refreshList();
      });
      catBox.appendChild(btn);
    }

    const fmtBox = $('formatChips');
    fmtBox.replaceChildren();
    for (const f of ov.formats) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'chip' + (state.fmt === f.id ? ' active' : '');
      btn.textContent = `${f.label} ${f.count}`;
      btn.addEventListener('click', () => {
        state.fmt = state.fmt === f.id ? '' : f.id;
        state.page = 1;
        refreshList();
      });
      fmtBox.appendChild(btn);
    }

    const mBox = $('mountList');
    mBox.replaceChildren();
    for (const m of ov.mounts.filter((x) => x.enabled)) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'nav-item' + (state.mountId === m.id ? ' active' : '');
      btn.title = m.path;
      const left = document.createElement('span');
      left.className = 'nav-left';
      const dot = document.createElement('span');
      dot.className = 'status-dot' + (m.enabled && m.exists ? '' : ' off');
      const label = document.createElement('span');
      label.textContent = m.name;
      left.append(dot, label);
      const cnt = document.createElement('span');
      cnt.className = 'count';
      cnt.textContent = String(m.count);
      btn.append(left, cnt);
      btn.addEventListener('click', () => {
        state.mountId = state.mountId === m.id ? '' : m.id;
        state.page = 1;
        refreshList();
      });
      mBox.appendChild(btn);
    }

    const tagSec = $('tagSection');
    const tagBox = $('tagChips');
    tagBox.replaceChildren();
    if (ov.tags && ov.tags.length) {
      tagSec.hidden = false;
      for (const tg of ov.tags) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'chip' + (state.tag === tg.name ? ' active' : '');
        btn.textContent = `#${tg.name} ${tg.count}`;
        btn.addEventListener('click', () => {
          state.tag = state.tag === tg.name ? '' : tg.name;
          state.page = 1;
          refreshList();
        });
        tagBox.appendChild(btn);
      }
    } else {
      tagSec.hidden = true;
    }
  }

  function renderActiveFilters() {
    renderSaved();
    $('btnDates').classList.toggle('active', !!(state.modifiedFrom || state.modifiedTo));
    const bar = $('activeFilters');
    bar.replaceChildren();
    const pills = [];
    if (state.modifiedFrom) pills.push({ label: t('fromDate') + ' ' + state.modifiedFrom, clear: () => { state.modifiedFrom = ''; } });
    if (state.modifiedTo) pills.push({ label: t('toDate') + ' ' + state.modifiedTo, clear: () => { state.modifiedTo = ''; } });
    if (state.starred) pills.push({ label: t('filterStarred'), clear: () => { state.starred = false; } });
    if (state.category && state.overview) {
      const c = state.overview.categories.find((x) => x.id === state.category);
      pills.push({ label: t('filterCategory', c ? c.name : state.category), clear: () => { state.category = ''; } });
    }
    if (state.mountId && state.overview) {
      const m = state.overview.mounts.find((x) => x.id === state.mountId);
      pills.push({ label: t('filterMount', m ? m.name : state.mountId), clear: () => { state.mountId = ''; } });
    }
    if (state.fmt) pills.push({ label: t('filterFmt', state.fmt.toUpperCase()), clear: () => { state.fmt = ''; } });
    if (state.tag) pills.push({ label: t('filterTag', state.tag), clear: () => { state.tag = ''; } });
    if (state.q.trim()) pills.push({ label: t('filterQuery', state.q.trim()), clear: () => { state.q = ''; $('searchInput').value = ''; } });

    bar.hidden = pills.length === 0;
    for (const p of pills) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'filter-pill';
      btn.textContent = `${p.label} ×`;
      btn.addEventListener('click', () => {
        p.clear();
        state.page = 1;
        refreshList();
      });
      bar.appendChild(btn);
    }
  }

  let listBusy = false;
  async function refreshList(selectEdge = '') {
    clearTimeout(searchTimer);
    listBusy = true;
    const seq = ++listRequestSeq;
    if (listAbortCtrl) listAbortCtrl.abort();
    const controller = new AbortController();
    listAbortCtrl = controller;

    renderSidebar();
    renderActiveFilters();
    const params = new URLSearchParams({
      ...filtersFor(state),
      page: String(state.page),
      page_size: String(state.pageSize),
    });
    const listEl = $('docList');
    try {
      const data = await api(`/api/documents?${params.toString()}`, { signal: controller.signal });
      if (seq !== listRequestSeq) return;
      state.total = data.total;
      const pages = Math.max(1, Math.ceil(data.total / state.pageSize));
      if (state.page > pages) {
        state.page = pages;
        return refreshList();
      }
      state.items = data.items;
      const current = state.currentDoc;
      if (current?.previewMode === 'pdf' && syncMatchPages(current)) renderReader(current);
      $('listMeta').textContent = state.q.trim()
        ? t('listMetaMatches', data.total)
        : t('listMetaTotal', data.total);
      renderDocList();
      renderPagination();
      if (selectEdge === 'first' || selectEdge === 'last') {
        selectResult(selectEdge === 'last' ? state.items.length - 1 : 0);
      }
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (seq !== listRequestSeq) return;
      listEl.replaceChildren();
      const errBox = document.createElement('div');
      errBox.className = 'reader-empty';
      errBox.textContent = t('loadListFailed', err.message);
      listEl.appendChild(errBox);
      state.items = [];
      $('pagination').hidden = true;
    } finally {
      if (seq === listRequestSeq) listBusy = false;
    }
  }

  function renderDocList() {
    const listEl = $('docList');
    listEl.replaceChildren();
    if (!state.items.length) {
      const empty = document.createElement('div');
      empty.className = 'reader-empty';
      empty.textContent = state.q.trim() ? t('emptySearch') : t('emptyFilter');
      listEl.appendChild(empty);
      return;
    }

    for (const doc of state.items) {
      const row = document.createElement('button');
      row.type = 'button';
      row.role = 'option';
      row.className = 'doc-row' + (state.selectedId === doc.id ? ' selected' : '');
      row.setAttribute('aria-selected', String(state.selectedId === doc.id));

      const top = document.createElement('div');
      top.className = 'doc-row-top';
      const badge = document.createElement('span');
      badge.className = 'fmt-badge';
      badge.dataset.fmt = doc.fmtGroup;
      badge.textContent = (doc.ext || doc.fmtGroup).replace('.', '');
      const title = document.createElement('span');
      title.className = 'doc-row-title';
      title.appendChild(buildHighlightedFragment(doc.title, state.q));
      top.append(badge, title);

      const sub = document.createElement('div');
      sub.className = 'doc-row-sub';
      const leftMeta = document.createElement('span');
      leftMeta.textContent = `${doc.categoryName}${doc.subcategory ? ' · ' + doc.subcategory : ''}`;
      const rightMeta = document.createElement('span');
      rightMeta.textContent = `${formatBytes(doc.size)} · ${formatDate(doc.mtime)}`;
      sub.append(leftMeta, rightMeta);

      row.append(top, sub);
      if (doc.matchPages?.length) {
        const hits = document.createElement('div');
        hits.className = 'doc-row-sub';
        hits.textContent = t('pdfHit', doc.matchPages[0]) +
          (doc.matchPages.length > 1 ? '  +' + (doc.matchPages.length - 1) : '');
        row.appendChild(hits);
      }
      if (doc.snippet) {
        const snip = document.createElement('div');
        snip.className = 'doc-row-snippet';
        snip.appendChild(buildHighlightedFragment(doc.snippet, state.q));
        row.appendChild(snip);
      }

      row.addEventListener('click', () => openDocument(doc.id));
      listEl.appendChild(row);
    }
  }

  function renderPagination() {
    const totalPages = Math.max(1, Math.ceil(state.total / state.pageSize));
    const nav = $('pagination');
    nav.hidden = totalPages <= 1;
    $('pageInfo').textContent = `${state.page} / ${totalPages}`;
    $('btnPrevPage').disabled = state.page <= 1;
    $('btnNextPage').disabled = state.page >= totalPages;
  }

  function replaceDocHash(doc) {
    const params = new URLSearchParams({ doc: doc.id });
    if (doc.hitPage) params.set('page', doc.hitPage);
    if (state.q && [...state.q].length <= 1024) params.set('q', state.q);
    history.replaceState(history.state, '', '#' + params);
  }

  function followDocHash() {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const positive = value => /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value));
    const id = params.get('doc');
    const page = params.get('page');
    const q = params.get('q') || '';
    if (!positive(id) || (page !== null && !positive(page)) ||
        [...q].length > 1024 || q.includes('\0') || new Set(q.split(/\s+/).filter(Boolean)).size > 64) return false;
    state.q = $('searchInput').value = q;
    state.page = 1;
    state.sort = $('sortSelect').value = q.trim() ? 'relevance' : 'mtime_desc';
    openDocument(Number(id), Number(page));
    return true;
  }

  function syncMatchPages(doc) {
    const pages = state.items.find(item => item.id === doc.id)?.matchPages || [];
    if (doc.matchQuery === state.q && doc.matchPages?.join() === pages.join()) return false;
    if (doc.matchQuery !== state.q) delete doc.linkPage;
    doc.matchQuery = state.q;
    doc.matchPages = pages;
    doc.hitPage = doc.linkPage ?? pages[0];
    return true;
  }

  async function openDocument(docId, page = 0) {
    const seq = ++docRequestSeq;
    if (docAbortCtrl) docAbortCtrl.abort();
    const controller = new AbortController();
    docAbortCtrl = controller;

    if (state.selectedId !== docId) $('tagAddInput').value = '';
    state.selectedId = docId;
    state.currentDoc = null;
    $('readerView').querySelector('.reader-header').hidden = true;
    $('readerModeSwitch').hidden = true;
    state.pdfView = 'embed';
    state.activeSheetIdx = 0;
    renderDocList();
    $('readerEmpty').hidden = true;
    $('readerView').hidden = false;
    $('readerBody').textContent = t('loadingPreview');

    try {
      const doc = await api(`/api/documents/${docId}/preview`, { signal: controller.signal });
      if (seq !== docRequestSeq) return;
      syncMatchPages(doc);
      if (doc.previewMode === 'pdf' && page && (!doc.pageCount || page <= doc.pageCount)) {
        doc.hitPage = doc.linkPage = page;
      }
      state.currentDoc = doc;
      renderReader(doc);
      $('readerView').querySelector('.reader-header').hidden = false;
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (seq !== docRequestSeq) return;
      $('readerBody').textContent = t('previewFailed', err.message);
    }
  }

  function renderReader(doc) {
    replaceDocHash(doc);
    const fmtEl = $('readerFmt');
    fmtEl.textContent = (doc.ext || doc.fmtGroup).replace('.', '');
    fmtEl.dataset.fmt = doc.fmtGroup;
    $('readerTitle').textContent = doc.title;
    $('readerPath').textContent = doc.relPath || doc.filename;
    $('readerPath').title = doc.path;
    $('readerSubcat').textContent = doc.subcategory || t('noSubcat');
    $('readerStats').textContent = `${formatBytes(doc.size)} · ${t('modifiedAt', formatDate(doc.mtime))}${doc.pageCount ? ` · ${t('pagesUnit', doc.pageCount)}` : ''}`;

    const starBtn = $('btnStarDoc');
    starBtn.classList.toggle('starred', !!doc.starred);

    const catSel = $('readerCategorySelect');
    catSel.replaceChildren();
    if (state.overview) {
      for (const c of state.overview.categories) {
        const opt = document.createElement('option');
        opt.value = c.id;
        opt.textContent = c.name;
        if (c.id === doc.category) opt.selected = true;
        catSel.appendChild(opt);
      }
    }

    renderReaderTags(doc);

    const noteEl = $('readerNote');
    if (doc.extractNote) {
      noteEl.textContent = doc.extractNote;
      noteEl.hidden = false;
    } else {
      noteEl.hidden = true;
    }

    const modeSwitch = $('readerModeSwitch');
    modeSwitch.hidden = doc.previewMode !== 'pdf';
    if (doc.previewMode === 'pdf') {
      const hits = $('pdfHits');
      hits.hidden = !doc.matchPages?.length;
      hits.setAttribute('aria-label', t('pdfHits'));
      hits.replaceChildren(new Option(t('pdfAll'), '', false, !doc.hitPage), ...(doc.matchPages || []).map(n =>
        new Option(t('pdfHit', n), String(n), false, n === doc.hitPage)));
      for (const b of modeSwitch.querySelectorAll('.tab-btn')) {
        b.classList.toggle('active', b.dataset.pdfView === state.pdfView);
      }
    }

    renderReaderBody(doc);
  }

  function renderReaderTags(doc) {
    const box = $('readerTags');
    box.replaceChildren();
    for (const tg of doc.tags || []) {
      const pill = document.createElement('span');
      pill.className = 'tag-pill';
      const txt = document.createElement('span');
      txt.textContent = `#${tg}`;
      const del = document.createElement('button');
      del.type = 'button';
      del.textContent = '×';
      del.title = t('removeTagTitle', tg);
      del.addEventListener('click', async () => {
        if (state.currentDoc !== doc) return;
        const next = (doc.tags || []).filter((x) => x !== tg);
        const updated = await api(`/api/documents/${doc.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ tags: next }),
        });
        loadOverview();
        if (state.currentDoc !== doc) return;
        doc.tags = updated.tags;
        renderReaderTags(doc);
      });
      pill.append(txt, del);
      box.appendChild(pill);
    }
  }

  function renderReaderBody(doc) {
    const body = $('readerBody');
    body.classList.remove('pdf-mode');
    body.replaceChildren();

    if (doc.previewMode === 'missing') {
      const p = document.createElement('p');
      p.textContent = t('missingOnDisk');
      body.appendChild(p);
      return;
    }

    if (doc.previewMode === 'pdf' && state.pdfView === 'embed') {
      body.classList.add('pdf-mode');
      const frame = document.createElement('iframe');
      frame.className = 'pdf-frame';
      frame.title = doc.title;
      frame.src = doc.pdfUrl + (doc.hitPage ? '#page=' + doc.hitPage : '');
      body.appendChild(frame);
      return;
    }

    if (doc.previewMode === 'markdown') {
      const div = document.createElement('div');
      div.className = 'prose';
      safeSetHTML(div, doc.renderedHtml || '', state.q.trim());
      body.appendChild(div);
      return;
    }

    if (doc.previewMode === 'sheets' && doc.structured && doc.structured.sheets) {
      const sheets = doc.structured.sheets;
      const tabs = document.createElement('div');
      tabs.className = 'sheet-tabs';
      sheets.forEach((sh, idx) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'tab-btn' + (idx === state.activeSheetIdx ? ' active' : '');
        btn.textContent = sh.name;
        btn.addEventListener('click', () => {
          state.activeSheetIdx = idx;
          renderReaderBody(doc);
        });
        tabs.appendChild(btn);
      });
      body.appendChild(tabs);

      const cur = sheets[state.activeSheetIdx] || sheets[0];
      const scroll = document.createElement('div');
      scroll.className = 'sheet-scroll';
      const table = document.createElement('table');
      table.className = 'sheet-table';
      const rows = cur ? cur.rows || [] : [];
      if (!rows.length) {
        const p = document.createElement('p');
        p.style.padding = '16px';
        p.textContent = t('emptySheet');
        scroll.appendChild(p);
      } else {
        const thead = document.createElement('thead');
        const tr0 = document.createElement('tr');
        for (const cell of rows[0]) {
          const th = document.createElement('th');
          th.appendChild(buildHighlightedFragment(cell, state.q));
          tr0.appendChild(th);
        }
        thead.appendChild(tr0);
        const tbody = document.createElement('tbody');
        for (let i = 1; i < rows.length; i += 1) {
          const tr = document.createElement('tr');
          for (const cell of rows[i]) {
            const td = document.createElement('td');
            td.appendChild(buildHighlightedFragment(cell, state.q));
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        table.append(thead, tbody);
        scroll.appendChild(table);
      }
      body.appendChild(scroll);
      return;
    }

    if (doc.previewMode === 'slides' && doc.structured && doc.structured.slides) {
      for (const sl of doc.structured.slides) {
        const card = document.createElement('section');
        card.className = 'slide-card';
        const num = document.createElement('div');
        num.className = 'slide-num';
        num.textContent = t('slideTitle', sl.page);
        card.appendChild(num);
        if (!sl.lines || !sl.lines.length) {
          const p = document.createElement('p');
          p.textContent = t('emptySlide');
          card.appendChild(p);
        } else {
          for (const ln of sl.lines) {
            const p = document.createElement('p');
            p.appendChild(buildHighlightedFragment(ln, state.q));
            card.appendChild(p);
          }
        }
        body.appendChild(card);
      }
      return;
    }

    if (doc.previewMode === 'legacy') {
      const box = document.createElement('div');
      box.className = 'legacy-box';
      const h3 = document.createElement('h3');
      h3.textContent = t('legacyHeading', doc.ext);
      const p = document.createElement('p');
      p.textContent = t('legacyDesc');
      box.append(h3, p);
      body.appendChild(box);
      return;
    }

    const pre = document.createElement('div');
    pre.className = 'plain-text';
    const text = doc.hitPage ? doc.rawText.split('\f')[doc.hitPage - 1] : doc.rawText?.replaceAll('\f', '\n\n');
    pre.appendChild(buildHighlightedFragment(text || t('noTextExtracted'), state.q));
    body.appendChild(pre);
  }

  /* Mount manager dialog */
  const mountsDialog = $('mountsDialog');
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    mountsDialog.addEventListener('click', (event) => {
      if (event.target !== mountsDialog) return;
      const rect = mountsDialog.getBoundingClientRect();
      const inside = (
        rect.top <= event.clientY && event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX && event.clientX <= rect.left + rect.width
      );
      if (!inside) mountsDialog.close();
    });
  }

  async function renderMountsDialog() {
    const data = await api('/api/mounts');
    const box = $('mountsDialogList');
    box.replaceChildren();
    if (!data.mounts.length) {
      const p = document.createElement('p');
      p.className = 'dialog-desc';
      p.textContent = t('noMountsYet');
      box.appendChild(p);
      return;
    }
    for (const m of data.mounts) {
      const row = document.createElement('div');
      row.className = 'mount-item';
      const info = document.createElement('div');
      info.className = 'mount-info';
      const nm = document.createElement('div');
      nm.className = 'mount-name';
      nm.textContent = m.name;
      if (m.ai_exclude) {
        const badge = document.createElement('span');
        badge.className = 'privacy-badge';
        badge.textContent = t('mountPrivateBadge');
        nm.appendChild(badge);
      }
      const mp = document.createElement('div');
      mp.className = 'mount-path';
      mp.textContent = m.path;
      info.append(nm, mp);

      const ops = document.createElement('div');
      ops.className = 'mount-ops';

      const aiBtn = document.createElement('button');
      aiBtn.type = 'button';
      aiBtn.className = 'btn btn-subtle';
      aiBtn.textContent = m.ai_exclude ? t('mountAiExcluded') : t('mountAiAllowed');
      aiBtn.addEventListener('click', async () => {
        await api(`/api/mounts/${m.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ ai_exclude: !m.ai_exclude }),
        });
        await renderMountsDialog();
        await loadOverview();
        showToast(t('toastAiUpdated'));
      });

      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'btn btn-subtle';
      toggle.textContent = m.enabled ? t('mountEnabled') : t('mountDisabled');
      toggle.addEventListener('click', async () => {
        await api(`/api/mounts/${m.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ enabled: !m.enabled }),
        });
        await renderMountsDialog();
        await loadOverview();
        showToast(m.enabled ? t('toastMountDisabled') : t('toastMountEnabled'));
      });

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'btn btn-subtle';
      del.textContent = t('mountRemove');
      del.addEventListener('click', async () => {
        await api(`/api/mounts/${m.id}`, { method: 'DELETE' });
        await renderMountsDialog();
        await loadOverview();
        showToast(t('toastMountRemoved'));
      });

      ops.append(aiBtn, toggle, del);
      row.append(info, ops);
      box.appendChild(row);
    }
  }

  /* Theme & language toggles */
  function initTheme() {
    const saved = localStorage.getItem('docvault_theme');
    if (saved === 'light' || saved === 'dark') {
      document.documentElement.dataset.theme = saved;
    }
    $('btnTheme').addEventListener('click', () => {
      const cur = document.documentElement.dataset.theme;
      const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      const next = cur ? (cur === 'dark' ? 'light' : 'dark') : (prefersDark ? 'light' : 'dark');
      document.documentElement.dataset.theme = next;
      localStorage.setItem('docvault_theme', next);
    });
  }

  $('btnLang').addEventListener('click', () => {
    currentLang = currentLang === 'en' ? 'zh' : 'en';
    localStorage.setItem('docvault_lang', currentLang);
    applyStaticI18n();
    if (state.overview) renderSidebar();
    updateSyncStatus(state.lastIndexer, state.lastScanAt);
    renderActiveFilters();
    $('listMeta').textContent = state.q.trim()
      ? t('listMetaMatches', state.total)
      : t('listMetaTotal', state.total);
    renderDocList();
    if (state.currentDoc) renderReader(state.currentDoc);
    if (mountsDialog.open) renderMountsDialog();
  });

  /* Event bindings */
  let searchTimer = null;
  const renderSaved = installSearchTools({ $, state, t, api, showToast, refreshList });
  $('searchInput').addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    state.q = e.target.value;
    state.page = 1;
    if (state.q.trim() && state.sort === 'mtime_desc') state.sort = 'relevance';
    if (!state.q.trim() && state.sort === 'relevance') state.sort = 'mtime_desc';
    $('sortSelect').value = state.sort;
    listBusy = true;
    ++listRequestSeq;
    listAbortCtrl?.abort();
    searchTimer = setTimeout(refreshList, 180);
  });

  $('sortSelect').addEventListener('change', (e) => {
    state.sort = e.target.value;
    state.page = 1;
    refreshList();
  });

  $('navAll').addEventListener('click', () => {
    state.modifiedFrom = '';
    state.modifiedTo = '';
    state.category = '';
    state.mountId = '';
    state.fmt = '';
    state.tag = '';
    state.starred = false;
    state.page = 1;
    refreshList();
  });

  $('navStarred').addEventListener('click', () => {
    state.starred = !state.starred;
    state.page = 1;
    refreshList();
  });

  $('btnPrevPage').addEventListener('click', () => {
    if (state.page > 1) {
      state.page -= 1;
      refreshList();
    }
  });

  $('btnNextPage').addEventListener('click', () => {
    state.page += 1;
    refreshList();
  });

  $('btnStarDoc').addEventListener('click', async () => {
    const doc = state.currentDoc;
    if (!doc) return;
    const next = !doc.starred;
    const updated = await api(`/api/documents/${doc.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ starred: next }),
    });
    loadOverview();
    if (state.currentDoc !== doc) return;
    doc.starred = updated.starred;
    $('btnStarDoc').classList.toggle('starred', updated.starred);
    showToast(updated.starred ? t('toastStarAdded') : t('toastStarRemoved'));
  });

  $('readerCategorySelect').addEventListener('change', async (e) => {
    const doc = state.currentDoc;
    if (!doc) return;
    const catId = e.target.value;
    const updated = await api(`/api/documents/${doc.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ category: catId }),
    });
    doc.category = updated.category;
    doc.categoryName = updated.categoryName;
    await loadOverview();
    await refreshList();
    if (state.currentDoc === doc) showToast(t('toastCategoryUpdated', updated.categoryName));
  });

  $('tagAddForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const doc = state.currentDoc;
    if (!doc) return;
    const input = $('tagAddInput');
    const val = input.value.trim();
    if (!val) return;
    const next = [...(doc.tags || []), val];
    const updated = await api(`/api/documents/${doc.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ tags: next }),
    });
    loadOverview();
    if (state.currentDoc !== doc) return;
    doc.tags = updated.tags;
    if (input.value.trim() === val) input.value = '';
    renderReaderTags(doc);
  });

  $('btnOpenExternal').addEventListener('click', async () => {
    if (!state.currentDoc) return;
    try {
      await api(`/api/documents/${state.currentDoc.id}/open`, { method: 'POST' });
      showToast(t('toastOpenedExternal'));
    } catch (err) {
      showToast(err.message);
    }
  });

  $('btnRevealFolder').addEventListener('click', async () => {
    if (!state.currentDoc) return;
    try {
      await api(`/api/documents/${state.currentDoc.id}/open?reveal=true`, { method: 'POST' });
    } catch (err) {
      showToast(err.message);
    }
  });

  $('pdfHits').addEventListener('change', (e) => {
    if (!state.currentDoc) return;
    state.currentDoc.hitPage = state.currentDoc.linkPage = Number(e.target.value);
    replaceDocHash(state.currentDoc);
    renderReaderBody(state.currentDoc);
  });

  $('readerModeSwitch').addEventListener('click', (e) => {
    const btn = e.target.closest('.tab-btn');
    if (!btn || !state.currentDoc) return;
    state.pdfView = btn.dataset.pdfView;
    for (const b of $('readerModeSwitch').querySelectorAll('.tab-btn')) {
      b.classList.toggle('active', b === btn);
    }
    renderReaderBody(state.currentDoc);
  });

  $('btnScanNow').addEventListener('click', async () => {
    try {
      const res = await api('/api/scan', { method: 'POST' });
      state.indexerRunning = true;
      updateSyncStatus((res && res.status) || { running: true }, state.lastScanAt);
      showToast(t('toastScanTriggered'));
      setTimeout(() => { pollSyncStatus(); }, 1200);
    } catch (err) {
      showToast(err.message);
    }
  });

  $('btnOpenMounts').addEventListener('click', async () => {
    $('mountFormMsg').textContent = '';
    await renderMountsDialog();
    mountsDialog.showModal();
  });

  $('btnCloseMounts').addEventListener('click', () => mountsDialog.close());

  $('addMountForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = $('mountFormMsg');
    msg.textContent = '';
    try {
      await api('/api/mounts', {
        method: 'POST',
        body: JSON.stringify({
          name: $('newMountName').value.trim(),
          path: $('newMountPath').value.trim(),
          ai_exclude: $('newMountAiExclude').checked,
        }),
      });
      $('newMountName').value = '';
      $('newMountPath').value = '';
      $('newMountAiExclude').checked = false;
      await renderMountsDialog();
      await loadOverview();
      showToast(t('toastMountAdded'));
    } catch (err) {
      msg.textContent = err.message;
    }
  });

  function selectResult(index) {
    const doc = state.items[index];
    if (!doc) return;
    openDocument(doc.id);
    const selected = $('docList').querySelector('.selected');
    selected?.focus({ preventScroll: true });
    selected?.scrollIntoView({ block: 'nearest' });
  }

  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey
        || document.querySelector('dialog[open]') || e.target.isContentEditable
        || e.target.closest('input, textarea, select, [role="textbox"]')) return;
    if (e.key === '/') {
      e.preventDefault();
      $('searchInput').focus();
      return;
    }
    if (listBusy || !state.items.length || !['j', 'k'].includes(e.key)) return;
    e.preventDefault();
    const step = e.key === 'j' ? 1 : -1;
    const current = state.items.findIndex(doc => doc.id === state.selectedId);
    const next = current === -1 ? (step > 0 ? 0 : state.items.length - 1) : current + step;
    if (next >= 0 && next < state.items.length) {
      selectResult(next);
    } else if ((step < 0 && state.page > 1) || (step > 0 && state.page * state.pageSize < state.total)) {
      state.page += step;
      refreshList(step > 0 ? 'first' : 'last');
    }
  });

  /* Periodic lightweight status polling */
  async function pollSyncStatus() {
    if (document.hidden || statusPollInFlight) return;
    statusPollInFlight = true;
    try {
      const st = await api('/api/status');
      const wasRunning = state.indexerRunning;
      const isRunning = !!(st.indexer && st.indexer.running);
      const prevScanAt = state.lastScanAt;
      const nextScanAt = st.last_scan_at || '';
      state.indexerRunning = isRunning;
      if (nextScanAt) state.lastScanAt = nextScanAt;
      updateSyncStatus(st.indexer, nextScanAt || state.lastScanAt);
      if (
        (wasRunning && !isRunning) ||
        (prevScanAt && nextScanAt && nextScanAt !== prevScanAt && !isRunning)
      ) {
        await loadOverview();
        await refreshList();
      }
    } catch (_) {
    } finally {
      statusPollInFlight = false;
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) pollSyncStatus();
  });

  setInterval(pollSyncStatus, 5000);

  applyStaticI18n();
  initTheme();
  window.addEventListener('hashchange', () => {
    if (followDocHash()) refreshList();
  });
  loadOverview().then(() => {
    followDocHash();
    return refreshList();
  }).catch((err) => {
    $('listMeta').textContent = t('loadListFailed', err.message);
    showToast(err.message);
  });
})();
