/* ==========================================================================
   UBUNTU SERVER, CUSTOM DOMAIN, NGINX REVERSE PROXY & SSL MANAGER
   YouTube API Hub - Cloud Control Center
   ========================================================================== */

let _serverStatusCache = null;

function _escapeServerHtml(str) {
    return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function setServerConsoleOutput(lines, title = null) {
    const outEl = document.getElementById('serverActionConsoleOutput');
    if (!outEl) return;
    const text = Array.isArray(lines) ? lines.filter(Boolean).join('\n') : String(lines || '');
    const stamp = new Date().toLocaleTimeString('en-GB');
    const header = title ? `[${stamp}] === ${title} ===\n` : '';
    outEl.textContent = header + (text || 'لا توجد مخرجات.');
    outEl.scrollTop = outEl.scrollHeight;
}

function switchServerConsoleTab(mode) {
    const outPane = document.getElementById('serverConsoleOutputPane');
    const nginxPane = document.getElementById('serverNginxPreviewPane');
    const btnOut = document.getElementById('btnServerTabOutput');
    const btnNginx = document.getElementById('btnServerTabNginx');

    if (mode === 'nginx') {
        if (outPane) outPane.style.display = 'none';
        if (nginxPane) nginxPane.style.display = 'block';
        if (btnOut) btnOut.classList.remove('active');
        if (btnNginx) btnNginx.classList.add('active');
        refreshNginxConfigPreview();
    } else {
        if (outPane) outPane.style.display = 'block';
        if (nginxPane) nginxPane.style.display = 'none';
        if (btnOut) btnOut.classList.add('active');
        if (btnNginx) btnNginx.classList.remove('active');
    }
}

async function copyTextWithFallback(text, successMsg = 'تم النسخ بنجاح!') {
    if (!text) {
        showToast('لا يوجد نص لنسخه.', 'error');
        return;
    }
    try {
        await navigator.clipboard.writeText(text);
        showToast(successMsg);
    } catch (e) {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        showToast(successMsg);
    }
}

async function loadServerStatus(refreshIp = false, silent = false) {
    try {
        const url = refreshIp ? '/api/server/status?refresh_ip=true' : '/api/server/status';
        const res = await apiFetch(url);
        if (!res.ok) return;
        const data = await res.json();
        _serverStatusCache = data;
        renderServerStatus(data);
        if (refreshIp && !silent) {
            showToast('تم تحديث حالة السيرفر وعنوان الـ IP العام.');
        }
    } catch (err) {
        console.error('Failed to load server status:', err);
        if (!silent) showToast('تعذر تحميل بيانات إدارة السيرفر.', 'error');
    }
}

function renderServerStatus(data) {
    const env = data.environment || {};
    const net = data.network || {};
    const cfg = data.config || {};
    const ssl = data.ssl || {};
    const nginx = data.nginx || {};
    const certbot = data.certbot || {};
    const ufw = data.ufw || {};
    const systemd = data.systemd || {};
    const integration = data.integration || {};

    // 1. شارة القائمة الجانبية
    const sideBadge = document.getElementById('sideServerBadge');
    if (sideBadge) {
        if (cfg.domain && ssl.active) {
            sideBadge.textContent = 'HTTPS ✓';
            sideBadge.style.background = 'var(--success-light)';
            sideBadge.style.color = 'var(--success)';
        } else if (cfg.domain) {
            sideBadge.textContent = 'HTTP';
            sideBadge.style.background = 'var(--warning-light)';
            sideBadge.style.color = 'var(--warning)';
        } else {
            sideBadge.textContent = 'IP Mode';
            sideBadge.style.background = 'var(--primary-light)';
            sideBadge.style.color = 'var(--primary)';
        }
    }

    // 2. شريط البيئة والصلاحيات
    const envBanner = document.getElementById('serverEnvBanner');
    if (envBanner) {
        const osBadge = `<span class="comp-badge primary">${_escapeServerHtml(env.os || env.platform || 'Unknown')}</span>`;
        const privBadge = env.can_manage_server
            ? `<span class="comp-badge healthy">✓ صلاحية تحكم كاملة (${_escapeServerHtml(env.privilege_mode)})</span>`
            : `<span class="comp-badge warning">وضع المعاينة (${env.is_docker ? 'حاوية Docker / سحابي' : 'بيئة غير Ubuntu/بدون root'})</span>`;

        const noticeText = env.can_manage_server
            ? `السيرفر جاهز لتنفيذ كافة عمليات ربط الدومين، توليد وتفعيل Nginx، وإصدار شهادات SSL تلقائياً بنقرة واحدة.`
            : `أنت تشاهد القسم حالياً على بيئة <strong>${_escapeServerHtml(env.os || env.platform)}</strong>. يمكنك اختبار توجيه الـ DNS ومعاينة/نسخ إعداد Nginx هنا، وعند التثبيت على سيرفر Ubuntu بأمر التثبيت الموحد تتفعّل إدارة Nginx و Certbot و UFW تلقائياً من هذه اللوحة.`;

        envBanner.innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; margin-bottom:8px;">
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                    ${osBadge}
                    ${privBadge}
                    <span class="comp-badge cyan" style="font-family:var(--font-mono);">Host: ${_escapeServerHtml(env.hostname || '-')} :${env.app_port || 8000}</span>
                </div>
                <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                    <a href="${_escapeServerHtml(net.dashboard_url || '/dashboard')}" target="_blank" rel="noopener" class="btn-action light-primary" style="padding:5px 12px; font-size:0.78rem;">
                        <span>🔗 الرابط النشط: ${_escapeServerHtml(net.public_url || '-')}</span>
                    </a>
                    <button class="btn-action" style="padding:5px 12px; font-size:0.78rem;" onclick="loadServerStatus(true)">
                        <span>🔄 تحديث الحالة</span>
                    </button>
                </div>
            </div>
            <p style="font-size:0.84rem; color:var(--text-muted); line-height:1.6; margin:0;">${noticeText}</p>
        `;
    }

    // 3. بطاقات KPI الأربع
    const ipValEl = document.getElementById('srvPublicIpVal');
    const ipSubEl = document.getElementById('srvPublicIpSub');
    if (ipValEl) ipValEl.textContent = net.public_ipv4 || 'غير متاح';
    if (ipSubEl) {
        ipSubEl.textContent = cfg.domain
            ? `الدومين النشط: ${cfg.domain}`
            : (net.public_ipv6 ? `IPv6: ${net.public_ipv6}` : 'يعمل حالياً عبر الـ IP');
    }

    const nginxValEl = document.getElementById('srvNginxVal');
    const nginxSubEl = document.getElementById('srvNginxSub');
    if (nginxValEl) {
        if (nginx.installed && nginx.running) {
            nginxValEl.textContent = 'يعمل بنشاط ✓';
            nginxValEl.style.color = 'var(--success)';
        } else if (nginx.installed) {
            nginxValEl.textContent = 'مثبت (متوقف)';
            nginxValEl.style.color = 'var(--warning)';
        } else {
            nginxValEl.textContent = 'غير مثبت';
            nginxValEl.style.color = 'var(--danger)';
        }
    }
    if (nginxSubEl) {
        nginxSubEl.textContent = nginx.version ? `${nginx.version}` : 'يتطلب تثبيت Nginx على Ubuntu';
    }

    const sslValEl = document.getElementById('srvSslVal');
    const sslSubEl = document.getElementById('srvSslSub');
    if (sslValEl) {
        if (ssl.active) {
            sslValEl.textContent = ssl.days_remaining != null ? `مؤمّن (${ssl.days_remaining} يوم)` : 'SSL نشط ✓';
            sslValEl.style.color = (ssl.days_remaining != null && ssl.days_remaining <= 14) ? 'var(--warning)' : 'var(--success)';
        } else {
            sslValEl.textContent = 'غير مفعّل';
            sslValEl.style.color = 'var(--text-muted)';
        }
    }
    if (sslSubEl) {
        sslSubEl.textContent = ssl.active
            ? (ssl.issuer || "Let's Encrypt")
            : (certbot.installed ? 'Certbot جاهز للإصدار' : 'يرجى ربط دومين وإصدار شهادة');
    }

    const fwValEl = document.getElementById('srvFirewallVal');
    const fwSubEl = document.getElementById('srvFirewallSub');
    if (fwValEl) {
        if (ufw.active) {
            fwValEl.textContent = 'UFW مفعّل ✓';
            fwValEl.style.color = 'var(--success)';
        } else if (ufw.installed) {
            fwValEl.textContent = 'UFW متوقف';
            fwValEl.style.color = 'var(--warning)';
        } else {
            fwValEl.textContent = 'غير متاح';
            fwValEl.style.color = 'var(--text-muted)';
        }
    }
    if (fwSubEl) {
        fwSubEl.textContent = systemd.available
            ? `خدمة النظام: ${systemd.active ? 'نشطة (active)' : systemd.state}`
            : `المنفذ الداخلي: ${env.app_port || 8000}`;
    }

    // 4. تعبئة حقول نموذج الدومين (فقط إذا لم يكن المستخدم يكتب فيها حالياً)
    const domainInput = document.getElementById('serverDomainInput');
    if (domainInput && document.activeElement !== domainInput) {
        domainInput.value = cfg.domain || '';
    }
    const emailInput = document.getElementById('serverSslEmailInput');
    if (emailInput && document.activeElement !== emailInput) {
        emailInput.value = cfg.email || '';
    }

    const setCheck = (id, val) => {
        const el = document.getElementById(id);
        if (el) el.checked = !!val;
    };
    setCheck('serverIncludeWwwToggle', cfg.include_www);
    setCheck('serverForceHttpsToggle', cfg.force_https !== false);
    setCheck('serverHstsToggle', cfg.enable_hsts);
    setCheck('serverBlockIpToggle', cfg.block_direct_ip);

    // 5. لوحة تفاصيل شهادة SSL
    const sslBox = document.getElementById('serverSslDetailsBox');
    if (sslBox) {
        let badgeCls = 'warning';
        if (ssl.status === 'valid') badgeCls = 'healthy';
        else if (ssl.status === 'expired') badgeCls = 'critical';

        const pct = ssl.days_remaining != null ? Math.min(100, Math.max(0, Math.round((ssl.days_remaining / 90) * 100))) : 0;
        const barColor = pct > 30 ? 'var(--success)' : (pct > 15 ? 'var(--warning)' : 'var(--danger)');

        sslBox.innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px; flex-wrap:wrap; gap:8px;">
                <span style="font-weight:700; color:var(--text-main); font-size:0.95rem;">
                    ${ssl.active ? '🔒 اتصال HTTPS مشفر ونشط' : '🔓 لا توجد شهادة SSL نشطة حالياً'}
                </span>
                <span class="comp-badge ${badgeCls}">${_escapeServerHtml(ssl.status_text || 'غير مثبتة')}</span>
            </div>
            <div style="display:grid; grid-template-columns:repeat(2, 1fr); gap:10px; font-size:0.82rem; margin-bottom:12px;">
                <div><span style="color:var(--text-muted);">الدومين:</span> <strong style="font-family:var(--font-mono); color:var(--text-main);">${_escapeServerHtml(cfg.domain || '--')}</strong></div>
                <div><span style="color:var(--text-muted);">الجهة المصدرة:</span> <strong style="color:var(--text-main);">${_escapeServerHtml(ssl.issuer || '--')}</strong></div>
                <div><span style="color:var(--text-muted);">تاريخ الإصدار:</span> <strong style="font-family:var(--font-mono); color:var(--text-main);">${_escapeServerHtml(ssl.valid_from || '--')}</strong></div>
                <div><span style="color:var(--text-muted);">تاريخ الانتهاء:</span> <strong style="font-family:var(--font-mono); color:var(--text-main);">${_escapeServerHtml(ssl.valid_until || '--')}</strong></div>
                <div><span style="color:var(--text-muted);">أداة Certbot:</span> <strong style="color:${certbot.installed ? 'var(--success)' : 'var(--danger)'};">${certbot.installed ? _escapeServerHtml(certbot.version || 'مثبتة') : 'غير مثبتة'}</strong></div>
                <div><span style="color:var(--text-muted);">التجديد التلقائي:</span> <strong style="color:${certbot.auto_renew_active ? 'var(--success)' : 'var(--warning)'};">${certbot.auto_renew_active ? 'مفعّل تلقائياً ✓' : 'غير مفعّل'}</strong></div>
            </div>
            ${ssl.active && ssl.days_remaining != null ? `
                <div style="margin-top:8px;">
                    <div style="display:flex; justify-content:space-between; font-size:0.76rem; color:var(--text-muted); margin-bottom:5px;">
                        <span>مدة صلاحية الشهادة (90 يوماً من Let's Encrypt)</span>
                        <strong style="font-family:var(--font-mono); color:var(--text-main);">${ssl.days_remaining} يوم متبقي</strong>
                    </div>
                    <div style="width:100%; height:8px; background:var(--bg-surface); border-radius:99px; overflow:hidden;">
                        <div style="width:${pct}%; height:100%; background:${barColor}; border-radius:99px; transition:width 0.4s ease;"></div>
                    </div>
                </div>
            ` : ''}
        `;
    }

    // إظهار زر تثبيت الأدوات إذا كان Nginx أو Certbot مفقوداً على Linux
    const installBtn = document.getElementById('btnInstallServerPrereqs');
    if (installBtn) {
        installBtn.style.display = (!nginx.installed || !certbot.installed) ? 'inline-flex' : 'none';
    }

    // 6. كود الربط مع Laravel .env
    const envCodeEl = document.getElementById('serverLaravelEnvSnippet');
    if (envCodeEl) {
        envCodeEl.textContent = integration.laravel_env || '';
    }

    // 7. قائمة قواعد UFW
    const ufwRulesBox = document.getElementById('serverUfwRulesBox');
    if (ufwRulesBox) {
        if (!ufw.installed) {
            ufwRulesBox.innerHTML = `<span style="color:var(--text-muted); font-size:0.82rem;">الجدار الناري UFW غير متوفر في البيئة الحالية.</span>`;
        } else if (!ufw.rules || ufw.rules.length === 0) {
            ufwRulesBox.innerHTML = `<span style="color:var(--text-muted); font-size:0.82rem;">${_escapeServerHtml(ufw.raw || 'لا توجد قواعد مفعّلة في UFW بعد.')}</span>`;
        } else {
            ufwRulesBox.innerHTML = ufw.rules
                .map(r => `<div style="font-family:var(--font-mono); font-size:0.78rem; padding:3px 0; border-bottom:1px solid var(--border-subtle); direction:ltr; text-align:left;">${_escapeServerHtml(r)}</div>`)
                .join('');
        }
    }

    // تحديث معاينة Nginx في الخلفية
    refreshNginxConfigPreview();
}

function _collectDomainFormPayload() {
    return {
        domain: (document.getElementById('serverDomainInput')?.value || '').trim(),
        email: (document.getElementById('serverSslEmailInput')?.value || '').trim(),
        include_www: !!document.getElementById('serverIncludeWwwToggle')?.checked,
        force_https: !!document.getElementById('serverForceHttpsToggle')?.checked,
        enable_hsts: !!document.getElementById('serverHstsToggle')?.checked,
        block_direct_ip: !!document.getElementById('serverBlockIpToggle')?.checked,
        auto_whitelist_domain: !!document.getElementById('serverAutoWhitelistToggle')?.checked,
        staging: !!document.getElementById('serverSslStagingToggle')?.checked,
    };
}

async function handleCheckServerDns() {
    const domain = (document.getElementById('serverDomainInput')?.value || '').trim();
    const resBox = document.getElementById('serverDnsResultBox');
    const btn = document.getElementById('btnCheckServerDns');

    if (!domain) {
        showToast('يرجى كتابة اسم الدومين أولاً لفحص الـ DNS.', 'error');
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span>جاري الفحص...</span>';
    }

    try {
        const res = await apiFetch('/api/server/dns/check', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ domain }),
        });
        const data = await res.json();

        if (resBox) {
            resBox.style.display = 'block';
            let border = 'var(--danger)';
            let bg = 'var(--danger-light)';
            let icon = '❌';

            if (data.status === 'matched') {
                border = 'var(--success)';
                bg = 'var(--success-light)';
                icon = '✅';
            } else if (data.status === 'mismatch') {
                border = 'var(--warning)';
                bg = 'var(--warning-light)';
                icon = '⚠️';
            }

            const resolvedList = [...(data.resolved_ipv4 || []), ...(data.resolved_ipv6 || [])].join(', ') || 'لا يوجد';
            resBox.style.borderColor = border;
            resBox.style.background = bg;
            resBox.innerHTML = `
                <div style="font-weight:700; color:var(--text-main); margin-bottom:6px;">${icon} ${_escapeServerHtml(data.message || '')}</div>
                <div style="display:flex; gap:16px; flex-wrap:wrap; font-size:0.78rem; font-family:var(--font-mono); color:var(--text-main); direction:ltr;">
                    <span>Server IP: <strong>${_escapeServerHtml(data.server_ipv4 || 'N/A')}</strong></span>
                    <span>DNS Records: <strong>${_escapeServerHtml(resolvedList)}</strong></span>
                </div>
            `;
        }

        setServerConsoleOutput(
            [
                `Domain: ${data.domain || domain}`,
                `Status: ${data.status || 'error'}`,
                `Server IPv4: ${data.server_ipv4 || 'N/A'}`,
                `Resolved IPv4: ${(data.resolved_ipv4 || []).join(', ') || 'None'}`,
                `Resolved IPv6: ${(data.resolved_ipv6 || []).join(', ') || 'None'}`,
                `Result: ${data.message || ''}`,
            ],
            'DNS Verification'
        );

        if (data.points_to_server) {
            showToast('توجيه الـ DNS صحيح ومطابق للسيرفر ✓');
        } else {
            showToast(data.message || 'تحقق من توجيه الـ DNS.', 'error');
        }
    } catch (err) {
        showToast('فشل فحص توجيه الـ DNS.', 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<span>🔍 فحص DNS</span>';
        }
    }
}

async function handleSaveServerDomain(alsoIssueSsl = false) {
    const payload = _collectDomainFormPayload();
    if (!payload.domain) {
        showToast('يرجى إدخال اسم الدومين أولاً (مثال: api.myacademy.com).', 'error');
        return;
    }

    const btnSave = document.getElementById('btnSaveServerDomain');
    const btnBoth = document.getElementById('btnSaveAndIssueSsl');
    if (btnSave) btnSave.disabled = true;
    if (btnBoth) btnBoth.disabled = true;

    switchServerConsoleTab('output');
    setServerConsoleOutput(
        alsoIssueSsl
            ? 'جاري ربط الدومين في Nginx ثم إصدار شهادة SSL عبر Let\'s Encrypt... يرجى الانتظار (قد يستغرق 15-45 ثانية).'
            : 'جاري حفظ إعدادات الدومين وتطبيق ملف Nginx Reverse Proxy...',
        alsoIssueSsl ? 'Bind Domain + Issue SSL' : 'Configure Domain & Nginx'
    );

    try {
        const res = await apiFetch('/api/server/domain/configure', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await res.json();

        if (!res.ok || !data.success) {
            const errMsg = data.detail || data.message || 'فشل ربط الدومين.';
            showToast(errMsg, 'error');
            setServerConsoleOutput([errMsg, ...(data.logs || [])], 'Domain Setup Error');
            return;
        }

        setServerConsoleOutput(data.logs || [data.message], 'Domain & Nginx Configured');
        if (data.overview) renderServerStatus(data.overview);

        if (alsoIssueSsl) {
            showToast('تم ربط الدومين، جاري الآن إصدار شهادة SSL...');
            await handleIssueSslCertificate(true);
        } else {
            showToast(data.message || 'تم ربط الدومين بنجاح!');
            refreshNginxConfigPreview();
        }
    } catch (err) {
        showToast('تعذر الاتصال بالسيرفر أثناء حفظ الدومين.', 'error');
    } finally {
        if (btnSave) btnSave.disabled = false;
        if (btnBoth) btnBoth.disabled = false;
    }
}

async function handleIssueSslCertificate(skipConfirm = false) {
    const payload = _collectDomainFormPayload();
    if (!payload.domain) {
        showToast('يرجى إدخال اسم الدومين قبل إصدار شهادة SSL.', 'error');
        return;
    }

    if (!skipConfirm && !confirm(`سيتم طلب شهادة SSL من Let's Encrypt للدومين (${payload.domain}) وتفعيل HTTPS على Nginx.\n\nتأكد من أن سجل DNS (A Record) يشير إلى هذا السيرفر. هل تريد المتابعة؟`)) {
        return;
    }

    const btnIssue = document.getElementById('btnIssueSslNow');
    if (btnIssue) {
        btnIssue.disabled = true;
        btnIssue.innerHTML = '<span>⏳ جاري إصدار شهادة SSL...</span>';
    }

    switchServerConsoleTab('output');
    setServerConsoleOutput('جاري التواصل مع Let\'s Encrypt عبر Certbot وإعداد HTTPS في Nginx... يرجى الانتظار...', 'SSL Issuance (Certbot)');

    try {
        const res = await apiFetch('/api/server/ssl/issue', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await res.json();

        setServerConsoleOutput(data.logs || [data.message || data.detail], 'SSL Issuance Result');

        if (res.ok && data.success) {
            showToast(data.message || 'تم إصدار شهادة SSL وتفعيل HTTPS بنجاح!');
            if (data.overview) renderServerStatus(data.overview);
            else loadServerStatus(false, true);
        } else {
            showToast(data.detail || data.message || 'فشل إصدار شهادة SSL.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم أثناء إصدار الشهادة.', 'error');
    } finally {
        if (btnIssue) {
            btnIssue.disabled = false;
            btnIssue.innerHTML = '<span>🔐 إصدار شهادة SSL الآن</span>';
        }
    }
}

async function handleRenewSslCertificate(force = false) {
    const btn = document.getElementById('btnRenewSslNow');
    if (btn) btn.disabled = true;

    switchServerConsoleTab('output');
    setServerConsoleOutput('جاري فحص وتجديد شهادات SSL عبر Certbot...', 'SSL Renewal');

    try {
        const res = await apiFetch('/api/server/ssl/renew', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ force }),
        });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], 'SSL Renewal Result');

        if (res.ok && data.success) {
            showToast(data.message || 'تم فحص/تجديد شهادة SSL بنجاح.');
            if (data.overview) renderServerStatus(data.overview);
        } else {
            showToast(data.detail || data.message || 'فشل تجديد الشهادة.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    } finally {
        if (btn) btn.disabled = false;
    }
}

async function handleRemoveServerDomain() {
    if (!confirm('هل تريد بالتأكيد إلغاء ربط الدومين وإرجاع السيرفر للعمل عبر عنوان الـ IP المباشر؟')) {
        return;
    }

    switchServerConsoleTab('output');
    try {
        const res = await apiFetch('/api/server/domain/remove', { method: 'POST' });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], 'Remove Domain');

        if (res.ok && data.success) {
            showToast(data.message || 'تم إلغاء الدومين والعودة لوضع الـ IP.');
            if (data.overview) renderServerStatus(data.overview);
            else loadServerStatus(false, true);
        } else {
            showToast(data.detail || data.message || 'فشل إلغاء الدومين.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    }
}

async function refreshNginxConfigPreview() {
    const codeEl = document.getElementById('serverNginxConfigCode');
    if (!codeEl) return;

    const p = _collectDomainFormPayload();
    const qs = new URLSearchParams();
    if (p.domain) qs.set('domain', p.domain);
    qs.set('include_www', String(p.include_www));
    qs.set('force_https', String(p.force_https));
    qs.set('enable_hsts', String(p.enable_hsts));
    qs.set('block_direct_ip', String(p.block_direct_ip));

    try {
        const res = await apiFetch(`/api/server/nginx/preview?${qs.toString()}`);
        if (!res.ok) return;
        const data = await res.json();
        codeEl.textContent = data.config || '# تعذر توليد المعاينة';
    } catch (err) {
        console.error('Failed to preview Nginx config:', err);
    }
}

function handleCopyNginxConfig() {
    const codeEl = document.getElementById('serverNginxConfigCode');
    copyTextWithFallback(codeEl ? codeEl.textContent : '', 'تم نسخ ملف إعداد Nginx بنجاح!');
}

function handleCopyServerPublicIp() {
    const ip = _serverStatusCache?.network?.public_ipv4 || '';
    copyTextWithFallback(ip, 'تم نسخ عنوان الـ IP العام بنجاح!');
}

function handleCopyLaravelEnvSnippet() {
    const el = document.getElementById('serverLaravelEnvSnippet');
    copyTextWithFallback(el ? el.textContent : '', 'تم نسخ إعدادات الربط لملف .env بنجاح!');
}

async function handleNginxAction(action) {
    switchServerConsoleTab('output');
    setServerConsoleOutput(`جاري تنفيذ أمر Nginx (${action})...`, `Nginx: ${action}`);
    try {
        const res = await apiFetch('/api/server/nginx/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action }),
        });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], `Nginx: ${action}`);
        if (res.ok && data.success) {
            showToast(data.message || 'تم تنفيذ الإجراء بنجاح.');
            loadServerStatus(false, true);
        } else {
            showToast(data.detail || data.message || 'فشل تنفيذ الإجراء.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    }
}

async function handleFirewallAction(action) {
    if (action === 'close_direct_port') {
        const hasDomain = !!(_serverStatusCache?.config?.domain);
        if (!confirm(
            hasDomain
                ? 'سيتم إغلاق المنفذ المباشر (8000) في UFW بحيث يكون الوصول عبر Nginx (المنفذين 80/443) فقط. هل تريد المتابعة؟'
                : 'تنبيه: لم تقم بربط دومين بعد! إغلاق المنفذ 8000 سيجعل الوصول عبر المنفذ 80 (Nginx) فقط. هل أنت متأكد؟'
        )) {
            return;
        }
    }

    switchServerConsoleTab('output');
    setServerConsoleOutput(`جاري تنفيذ أمر الجدار الناري (${action})...`, `UFW Firewall: ${action}`);
    try {
        const res = await apiFetch('/api/server/firewall/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action }),
        });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], `UFW Firewall: ${action}`);
        if (res.ok && data.success) {
            showToast(data.message || 'تم تحديث قواعد الجدار الناري.');
            if (data.overview) renderServerStatus(data.overview);
            else loadServerStatus(false, true);
        } else {
            showToast(data.detail || data.message || 'فشل تنفيذ أمر UFW.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    }
}

async function handleSystemdAction(action) {
    switchServerConsoleTab('output');
    setServerConsoleOutput(`جاري جلب بيانات خدمة النظام (${action})...`, `Systemd: ${action}`);
    try {
        const res = await apiFetch('/api/server/service/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action }),
        });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], `Systemd: ${action}`);
        if (res.ok && data.success) {
            showToast(data.message || 'تم جلب بيانات الخدمة.');
        } else {
            showToast(data.detail || data.message || 'تعذر تنفيذ الأمر.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    }
}

async function handleInstallServerPrerequisites() {
    if (!confirm('سيتم تثبيت Nginx و Certbot و UFW تلقائياً عبر apt-get على سيرفر Ubuntu. قد تستغرق العملية 1-2 دقيقة. هل تريد البدء؟')) {
        return;
    }

    const btn = document.getElementById('btnInstallServerPrereqs');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span>⏳ جاري التثبيت...</span>';
    }

    switchServerConsoleTab('output');
    setServerConsoleOutput('جاري تحديث الحزم وتثبيت nginx و certbot و python3-certbot-nginx و ufw... يرجى الانتظار...', 'Install Prerequisites');

    try {
        const res = await apiFetch('/api/server/prerequisites/install', { method: 'POST' });
        const data = await res.json();
        setServerConsoleOutput(data.logs || [data.message || data.detail], 'Install Prerequisites Result');

        if (res.ok && data.success) {
            showToast(data.message || 'تم تثبيت أدوات السيرفر بنجاح!');
            if (data.overview) renderServerStatus(data.overview);
            else loadServerStatus(false, true);
        } else {
            showToast(data.detail || data.message || 'فشل تثبيت أدوات السيرفر.', 'error');
        }
    } catch (err) {
        showToast('تعذر الاتصال بالخادم.', 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<span>⚡ تثبيت Nginx و Certbot تلقائياً</span>';
        }
    }
}

window.loadServerStatus = loadServerStatus;
window.switchServerConsoleTab = switchServerConsoleTab;
window.handleCheckServerDns = handleCheckServerDns;
window.handleSaveServerDomain = handleSaveServerDomain;
window.handleIssueSslCertificate = handleIssueSslCertificate;
window.handleRenewSslCertificate = handleRenewSslCertificate;
window.handleRemoveServerDomain = handleRemoveServerDomain;
window.refreshNginxConfigPreview = refreshNginxConfigPreview;
window.handleCopyNginxConfig = handleCopyNginxConfig;
window.handleCopyServerPublicIp = handleCopyServerPublicIp;
window.handleCopyLaravelEnvSnippet = handleCopyLaravelEnvSnippet;
window.handleNginxAction = handleNginxAction;
window.handleFirewallAction = handleFirewallAction;
window.handleSystemdAction = handleSystemdAction;
window.handleInstallServerPrerequisites = handleInstallServerPrerequisites;
