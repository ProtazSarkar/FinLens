import React, { useState, useEffect, useCallback } from 'react';
import { useApp } from '../context/AppContext';
import { api } from '../services/api';
import {
  WalletIcon,
  SparklesIcon,
  SendIcon,
  ChartIcon,
  CreditCardIcon,
  RefreshIcon,
  DownloadIcon,
  CheckCircleIcon,
  AlertTriangleIcon,
  ShieldCheckIcon,
} from '../components/Icons';
import { DonutPieChart, BarTrendChart, getCategoryColor } from '../components/Charts';

const CATEGORY_OPTIONS = [
  'Entertainment',
  'Groceries',
  'Healthcare',
  'Online_Shopping',
  'Restaurants',
  'Shopping',
  'Travel',
  'Utilities',
  'Cloud & Infrastructure',
  'Investments & Treasury',
];

const SOURCE_LABELS = {
  text_rules: 'Merchant Text',
  counterparty_history: 'History Memory',
  ml_amount_prior: 'Amount Prior',
  fused: 'Fused Signals',
  user_verified: 'User Verified',
  legacy_seeded: 'Seeded Baseline',
  legacy_model: 'Legacy Model',
};

const INCOME_OPTIONS = ['', '<25k', '25k-50k', '50k-1L', '1L-2L', '2L+'];
const GOAL_OPTIONS = [
  '',
  'Track Daily Spend',
  'Reduce Discretionary Dining',
  'Control Monthly Budget',
  'Build Emergency Savings',
  'Business Expense Monitoring',
];

export default function UserDashboard() {
  const { users, activeUser, setActiveUser, showToast, navigateToSendMoney, refreshAll } = useApp();

  const [dashboard, setDashboard] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Editable user info & goals form
  const [profileForm, setProfileForm] = useState({
    monthly_budget: '',
    income_range: '',
    primary_city: '',
    primary_goal: '',
  });
  const [savingProfile, setSavingProfile] = useState(false);

  // Active-learning review queue state
  const [reviewMode, setReviewMode] = useState('flagged'); // 'flagged' | 'all'
  const [selectedLabels, setSelectedLabels] = useState({});
  const [notes, setNotes] = useState({});
  const [submittingId, setSubmittingId] = useState(null);

  const userId = activeUser?.id || (users.length > 0 ? users[0].id : null);

  const loadDashboard = useCallback(async (uid) => {
    if (!uid) return;
    setLoading(true);
    setError('');
    try {
      const res = await api.getUserDashboard(uid);
      const d = res.dashboard;
      setDashboard(d);
      setProfileForm({
        monthly_budget: d?.profile?.monthly_budget ? String(d.profile.monthly_budget) : '',
        income_range: d?.profile?.income_range || '',
        primary_city: d?.profile?.primary_city || '',
        primary_goal: d?.profile?.primary_goal || '',
      });
    } catch (err) {
      setError(err.data?.error || err.message || 'Failed to load user dashboard.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard(userId);
  }, [userId, loadDashboard]);

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    if (!userId) return;
    setSavingProfile(true);
    try {
      await api.updateUserProfile(userId, {
        monthly_budget: parseFloat(profileForm.monthly_budget) || 0,
        income_range: profileForm.income_range,
        primary_city: profileForm.primary_city,
        primary_goal: profileForm.primary_goal,
      });
      showToast('User profile & budget preferences saved.', 'success');
      await loadDashboard(userId);
    } catch (err) {
      showToast(err.data?.error || err.message || 'Could not save profile.', 'error');
    } finally {
      setSavingProfile(false);
    }
  };

  const handleVerifyTx = async (tx, explicitCat = null) => {
    const cat = explicitCat || selectedLabels[tx.id] || tx.category;
    setSubmittingId(tx.id);
    try {
      await api.submitFeedback(tx.id, {
        category: cat,
        note: notes[tx.id] || '',
      });
      showToast(`Tx #${tx.id} confirmed as ${cat}. Counterparty memory updated!`, 'success');
      await Promise.all([loadDashboard(userId), refreshAll()]);
    } catch (err) {
      showToast(err.data?.error || err.message || 'Failed to save label.', 'error');
    } finally {
      setSubmittingId(null);
    }
  };

  const handleExportFeedbackCSV = async () => {
    try {
      const res = await api.exportClassifierFeedback();
      const rows = res.rows || [];
      if (!rows.length) {
        showToast('No classifier feedback rows collected yet. Verify a transaction first!', 'info');
        return;
      }
      const headers = [
        'transaction_id', 'sender_id', 'receiver_id', 'amount', 'payment_method',
        'location', 'timestamp_hour', 'is_weekend', 'predicted_category',
        'predicted_confidence', 'decision_source', 'uncertainty_score', 'needs_review',
        'user_confirmed_category', 'user_note', 'final_label', 'created_at',
      ];
      const csvLines = [
        headers.join(','),
        ...rows.map((r) =>
          headers
            .map((h) => {
              const v = r[h] ?? '';
              return `"${String(v).replace(/"/g, '""')}"`;
            })
            .join(',')
        ),
      ];
      const blob = new Blob([csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `finlens_classifier_feedback_${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      showToast(`Exported ${rows.length} labeled feedback record(s).`, 'success');
    } catch (err) {
      showToast('Failed to export feedback dataset.', 'error');
    }
  };

  const summary = dashboard?.summary || {};
  const mostSpent = dashboard?.most_spent_category;
  const mostFreq = dashboard?.most_frequent_category;
  const categories = dashboard?.categories || [];
  const monthlyTrends = dashboard?.monthly_trends || [];
  const topCounterparties = dashboard?.top_counterparties || [];
  const classifierStats = dashboard?.classifier_stats || {};
  const reviewQueue = dashboard?.review_queue || [];
  const recentTxs = dashboard?.recent_transactions || [];
  const displayQueue = reviewMode === 'flagged' ? reviewQueue : recentTxs;

  const budgetTarget = dashboard?.profile?.monthly_budget || 0;
  const budgetPct = summary.budget_used_pct;

  return (
    <div className="page-container">
      {/* Header */}
      <div className="view-header">
        <div className="view-title-group">
          <h1>User Spending Dashboard</h1>
          <p className="view-subtitle">
            Per-account spend tracking, top spending category, user info collection, and active-learning review queue
          </p>
        </div>

        <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'center', flexWrap: 'wrap' }}>
          {users.length > 0 && (
            <select
              value={userId || ''}
              onChange={(e) => {
                const chosen = users.find((u) => u.id === Number(e.target.value));
                if (chosen) setActiveUser(chosen);
              }}
              style={{ width: 'auto', minWidth: '210px', fontWeight: 600 }}
            >
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.username} ({u.user_type || 'Personal'})
                </option>
              ))}
            </select>
          )}
          <button onClick={() => loadDashboard(userId)} className="btn-secondary btn-sm">
            <RefreshIcon size={14} className={loading ? 'animate-spin' : ''} /> Refresh
          </button>
          <button onClick={() => navigateToSendMoney(dashboard?.user)} className="btn-primary btn-sm">
            <SendIcon size={14} /> Send Money
          </button>
        </div>
      </div>

      {error && (
        <div style={{
          padding: '0.85rem 1rem',
          background: 'var(--danger-bg)',
          border: '1px solid var(--danger-border)',
          color: 'var(--danger-text)',
          borderRadius: 'var(--radius-md)',
          marginBottom: '1.25rem',
        }}>
          {error}
        </div>
      )}

      {/* KPI Cards */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <div>
            <div className="kpi-label">Total Spent (Outflow)</div>
            <div className="kpi-value">
              ₹{Number(summary.total_spent || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
            </div>
            <div className="kpi-subtext">
              {summary.sent_count || 0} outgoing transfer(s) • Avg ₹{Number(summary.avg_ticket || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
            </div>
          </div>
          <div className="kpi-icon-wrap" style={{ background: '#fee2e2', color: '#dc2626' }}>
            <CreditCardIcon size={22} />
          </div>
        </div>

        <div className="kpi-card">
          <div>
            <div className="kpi-label">Total Received (Inflow)</div>
            <div className="kpi-value">
              ₹{Number(summary.total_received || 0).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
            </div>
            <div className="kpi-subtext">
              {summary.received_count || 0} incoming • Balance ₹{Number(dashboard?.user?.balance || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
            </div>
          </div>
          <div className="kpi-icon-wrap" style={{ background: 'var(--success-bg)', color: 'var(--success)' }}>
            <WalletIcon size={22} />
          </div>
        </div>

        <div className="kpi-card" style={{ borderColor: mostSpent ? 'var(--primary-border)' : undefined }}>
          <div>
            <div className="kpi-label">Most Spent Category</div>
            <div className="kpi-value" style={{ fontSize: '1.35rem', color: 'var(--primary)' }}>
              {mostSpent ? mostSpent.category : 'No spend yet'}
            </div>
            <div className="kpi-subtext">
              {mostSpent
                ? `₹${Number(mostSpent.total_amount).toLocaleString('en-IN')} (${mostSpent.percentage}% share, ${mostSpent.count} txs)`
                : 'Send a transaction to populate'}
            </div>
          </div>
          <div className="kpi-icon-wrap" style={{ background: 'var(--primary-subtle)', color: 'var(--primary)' }}>
            <ChartIcon size={22} />
          </div>
        </div>

        <div className="kpi-card">
          <div>
            <div className="kpi-label">Needs Review (Ambiguous)</div>
            <div className="kpi-value" style={{ color: (classifierStats.needs_review_count || 0) > 0 ? '#d97706' : 'var(--success)' }}>
              {classifierStats.needs_review_count || 0}
            </div>
            <div className="kpi-subtext">
              {classifierStats.user_verified_count || 0} user-verified • {mostFreq ? `Frequent: ${mostFreq.category}` : 'No data yet'}
            </div>
          </div>
          <div className="kpi-icon-wrap" style={{ background: '#fef3c7', color: '#d97706' }}>
            <AlertTriangleIcon size={22} />
          </div>
        </div>
      </div>

      {/* Charts Row */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: '1.5rem', marginBottom: '1.5rem' }}>
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
            <div>
              <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: 0 }}>
                {dashboard?.basis === 'inflow' ? 'Category Inflow Share' : 'Category Spend Share'}
              </h3>
              <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
                Breakdown for <strong>{dashboard?.user?.username || 'selected account'}</strong>
              </p>
            </div>
            <span className="badge badge-default">{categories.length} Categories</span>
          </div>
          <DonutPieChart
            data={categories.map((c) => ({
              label: c.category,
              value: c.total_amount,
              count: c.count,
            }))}
            size={215}
          />
        </div>

        <div className="card" style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.25rem' }}>
              <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: 0 }}>Monthly Spend Trajectory</h3>
              <span className="badge badge-personal">{summary.active_month_label || 'Active Period'}</span>
            </div>
            <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0 0 1rem' }}>
              {monthlyTrends.length} active month(s) recorded
            </p>
            {monthlyTrends.length > 0 ? (
              <BarTrendChart data={monthlyTrends} height={185} />
            ) : (
              <div style={{ padding: '2.5rem 1rem', textAlign: 'center', color: 'var(--text-muted)' }}>
                No monthly transactions yet for this account.
              </div>
            )}
          </div>

          {budgetTarget > 0 && (
            <div style={{ marginTop: '1rem', paddingTop: '0.85rem', borderTop: '1px solid var(--border)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.82rem', marginBottom: '0.35rem' }}>
                <span>
                  {summary.active_month_label} spend vs budget:{' '}
                  <strong>₹{Number(summary.active_month_spend || 0).toLocaleString('en-IN')} / ₹{Number(budgetTarget).toLocaleString('en-IN')}</strong>
                </span>
                <strong style={{ color: budgetPct > 100 ? 'var(--danger)' : 'var(--success)' }}>
                  {budgetPct}%
                </strong>
              </div>
              <div className="progress-bar-bg" style={{ height: '8px' }}>
                <div
                  className="progress-bar-fill"
                  style={{
                    width: `${Math.min(100, Math.max(2, budgetPct || 0))}%`,
                    backgroundColor: budgetPct > 100 ? 'var(--danger)' : budgetPct > 80 ? '#d97706' : 'var(--success)',
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Category Table + Collect User Information Form */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))', gap: '1.5rem', marginBottom: '1.5rem' }}>
        <div className="card">
          <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: '0 0 0.25rem' }}>
            Category Breakdown & Top Spend Ranking
          </h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0 0 1rem' }}>
            Ranked from highest to lowest rupee spend
          </p>

          {categories.length === 0 ? (
            <p style={{ color: 'var(--text-muted)', fontSize: '0.875rem' }}>No transactions yet.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.8rem' }}>
              {categories.map((cat) => (
                <div key={cat.category}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.84rem', marginBottom: '0.25rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
                      <span
                        style={{
                          width: '9px',
                          height: '9px',
                          borderRadius: '50%',
                          background: getCategoryColor(cat.category),
                        }}
                      />
                      <strong>{cat.category}</strong>
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-light)' }}>
                        {cat.count} tx • avg ₹{Number(cat.avg_amount).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
                      </span>
                    </div>
                    <span>
                      <strong>₹{Number(cat.total_amount).toLocaleString('en-IN')}</strong>{' '}
                      <span style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>({cat.percentage}%)</span>
                    </span>
                  </div>
                  <div className="progress-bar-bg" style={{ height: '7px' }}>
                    <div
                      className="progress-bar-fill"
                      style={{
                        width: `${Math.min(100, Math.max(3, cat.percentage))}%`,
                        backgroundColor: getCategoryColor(cat.category),
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* User Profile & Context Collection Card */}
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.25rem' }}>
            <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: 0 }}>
              User Spending Profile (Collected Info)
            </h3>
            <span className="badge badge-groceries">Saved to DB</span>
          </div>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0 0 1rem' }}>
            Collect city, income band, monthly budget, and goal to contextualize this user's transactions.
          </p>

          <form onSubmit={handleSaveProfile} style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
              <div>
                <label>Monthly Budget (INR)</label>
                <input
                  type="number"
                  min="0"
                  step="100"
                  placeholder="e.g. 25000"
                  value={profileForm.monthly_budget}
                  onChange={(e) => setProfileForm((p) => ({ ...p, monthly_budget: e.target.value }))}
                />
              </div>
              <div>
                <label>Primary City</label>
                <input
                  type="text"
                  placeholder="e.g. Kolkata, Bangalore"
                  value={profileForm.primary_city}
                  onChange={(e) => setProfileForm((p) => ({ ...p, primary_city: e.target.value }))}
                />
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
              <div>
                <label>Monthly Income Range</label>
                <select
                  value={profileForm.income_range}
                  onChange={(e) => setProfileForm((p) => ({ ...p, income_range: e.target.value }))}
                >
                  {INCOME_OPTIONS.map((opt) => (
                    <option key={opt || 'blank'} value={opt}>
                      {opt ? `₹${opt} / month` : 'Select range...'}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label>Primary Goal</label>
                <select
                  value={profileForm.primary_goal}
                  onChange={(e) => setProfileForm((p) => ({ ...p, primary_goal: e.target.value }))}
                >
                  {GOAL_OPTIONS.map((opt) => (
                    <option key={opt || 'blank'} value={opt}>
                      {opt || 'Select goal...'}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '0.25rem' }}>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-light)' }}>
                {dashboard?.profile?.updated_at
                  ? `Last updated: ${new Date(dashboard.profile.updated_at).toLocaleString()}`
                  : 'Not yet configured'}
              </span>
              <button type="submit" className="btn-primary btn-sm" disabled={savingProfile}>
                <CheckCircleIcon size={14} /> {savingProfile ? 'Saving...' : 'Save Profile'}
              </button>
            </div>
          </form>
        </div>
      </div>

      {/* Top Counterparties + Classifier Signal Diagnostics */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: '1.5rem', marginBottom: '1.5rem' }}>
        <div className="card">
          <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: '0 0 0.25rem' }}>
            Top Counterparties
          </h3>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0 0 1rem' }}>
            Repeat merchants & contacts powering Layer 2 history memory
          </p>
          {topCounterparties.length === 0 ? (
            <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>No counterparties yet.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
              {topCounterparties.map((cp) => (
                <div
                  key={cp.id}
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '0.55rem 0.7rem',
                    background: 'var(--bg-subtle)',
                    borderRadius: 'var(--radius-sm)',
                    fontSize: '0.84rem',
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, color: 'var(--text-main)' }}>
                      {cp.name.replace(/_/g, ' ')}
                    </div>
                    <div style={{ fontSize: '0.73rem', color: 'var(--text-muted)' }}>
                      {cp.count} tx • top: {cp.top_category}
                    </div>
                  </div>
                  <strong style={{ color: 'var(--text-main)' }}>
                    ₹{Number(cp.total_amount).toLocaleString('en-IN')}
                  </strong>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.25rem' }}>
            <h3 style={{ fontSize: '1.1rem', color: 'var(--text-main)', margin: 0 }}>
              How Random Data Points Are Handled
            </h3>
            <button onClick={handleExportFeedbackCSV} className="btn-secondary btn-sm">
              <DownloadIcon size={13} /> Export Labels
            </button>
          </div>
          <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: '0 0 1rem' }}>
            3-layer fusion breaks mid-range rupee overlap (`₹185–₹3,678`) using text cues, counterparty history, and user verification.
          </p>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '0.6rem', marginBottom: '1rem' }}>
            <div style={{ background: 'var(--bg-subtle)', padding: '0.6rem', borderRadius: 'var(--radius-sm)', textAlign: 'center' }}>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Avg Confidence</div>
              <div style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--primary)' }}>
                {((classifierStats.avg_confidence || 0) * 100).toFixed(1)}%
              </div>
            </div>
            <div style={{ background: 'var(--bg-subtle)', padding: '0.6rem', borderRadius: 'var(--radius-sm)', textAlign: 'center' }}>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>User Verified</div>
              <div style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--success)' }}>
                {classifierStats.user_verified_count || 0}
              </div>
            </div>
            <div style={{ background: 'var(--bg-subtle)', padding: '0.6rem', borderRadius: 'var(--radius-sm)', textAlign: 'center' }}>
              <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>Avg Entropy</div>
              <div style={{ fontSize: '1.1rem', fontWeight: 800, color: 'var(--ai)' }}>
                {Number(classifierStats.avg_uncertainty || 0).toFixed(2)}
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            {(classifierStats.source_breakdown || []).map((row) => (
              <div key={row.source} style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.82rem' }}>
                <span style={{ color: 'var(--text-body)', fontWeight: 600 }}>
                  {SOURCE_LABELS[row.source] || row.source}
                </span>
                <span className="badge badge-default">{row.count}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Active Learning Review Queue */}
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.6rem' }}>
          <div>
            <h3 style={{ fontSize: '1.15rem', color: 'var(--text-main)', margin: 0, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
              <ShieldCheckIcon size={18} style={{ color: 'var(--ai)' }} /> Active-Learning Verification Queue
            </h3>
            <p style={{ fontSize: '0.8rem', color: 'var(--text-muted)', margin: 0 }}>
              Confirm or relabel transactions with 1 click — updates counterparty memory immediately and saves clean training rows.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '0.4rem' }}>
            <button
              type="button"
              className={`chip-btn ${reviewMode === 'flagged' ? 'active' : ''}`}
              onClick={() => setReviewMode('flagged')}
            >
              Needs Review ({reviewQueue.length})
            </button>
            <button
              type="button"
              className={`chip-btn ${reviewMode === 'all' ? 'active' : ''}`}
              onClick={() => setReviewMode('all')}
            >
              All Recent ({recentTxs.length})
            </button>
          </div>
        </div>

        {displayQueue.length === 0 ? (
          <div style={{ padding: '2rem', textAlign: 'center', background: 'var(--bg-subtle)', borderRadius: 'var(--radius-md)', color: 'var(--text-muted)' }}>
            <SparklesIcon size={20} style={{ color: 'var(--success)', marginBottom: '0.35rem' }} />
            <div>
              {reviewMode === 'flagged'
                ? 'No uncertain transactions waiting for review. Switch to "All Recent" to verify or relabel any row.'
                : 'No transactions found for this account yet.'}
            </div>
          </div>
        ) : (
          <div className="table-container">
            <table>
              <thead>
                <tr>
                  <th>Tx</th>
                  <th>Counterparty / Descriptor</th>
                  <th>Amount</th>
                  <th>Current Prediction</th>
                  <th>Top-3 Candidates</th>
                  <th>Confirm / Relabel + Note</th>
                </tr>
              </thead>
              <tbody>
                {displayQueue.map((tx) => {
                  const chosenLabel = selectedLabels[tx.id] ?? tx.category;
                  const candidates = tx.top_candidates || [];
                  const isVerified = Boolean(tx.user_confirmed_category);

                  return (
                    <tr key={tx.id}>
                      <td style={{ fontWeight: 700, color: 'var(--text-muted)' }}>#{tx.id}</td>
                      <td>
                        <div style={{ fontWeight: 600, color: 'var(--text-main)' }}>
                          {tx.sender_id === userId ? tx.receiver_username : tx.sender_username}
                        </div>
                        <div style={{ fontSize: '0.74rem', color: 'var(--text-muted)', maxWidth: '200px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {tx.location || 'Direct'}
                        </div>
                      </td>
                      <td style={{ fontWeight: 700 }}>
                        ₹{Number(tx.amount || 0).toLocaleString('en-IN')}
                      </td>
                      <td>
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.2rem' }}>
                          <span className={`badge badge-${(tx.category || '').toLowerCase().replace(/\s+/g, '_')}`}>
                            {tx.category}
                          </span>
                          <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>
                            {((tx.confidence || 0) * 100).toFixed(0)}% • {SOURCE_LABELS[tx.decision_source] || tx.decision_source}
                          </span>
                        </div>
                      </td>
                      <td>
                        {candidates.length > 0 ? (
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
                            {candidates.map((c) => (
                              <button
                                key={c.category}
                                type="button"
                                className="chip-btn"
                                style={{ padding: '0.2rem 0.5rem', fontSize: '0.72rem' }}
                                onClick={() => handleVerifyTx(tx, c.category)}
                                disabled={submittingId === tx.id}
                              >
                                {c.category} ({Math.round(c.probability * 100)}%)
                              </button>
                            ))}
                          </div>
                        ) : (
                          <span style={{ fontSize: '0.75rem', color: 'var(--text-light)' }}>—</span>
                        )}
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center', flexWrap: 'wrap' }}>
                          <select
                            value={chosenLabel}
                            onChange={(e) => setSelectedLabels((prev) => ({ ...prev, [tx.id]: e.target.value }))}
                            style={{ width: 'auto', fontSize: '0.78rem', padding: '0.3rem 0.5rem' }}
                          >
                            {CATEGORY_OPTIONS.map((c) => (
                              <option key={c} value={c}>{c}</option>
                            ))}
                          </select>
                          <input
                            type="text"
                            placeholder="Optional note"
                            value={notes[tx.id] ?? tx.user_note ?? ''}
                            onChange={(e) => setNotes((prev) => ({ ...prev, [tx.id]: e.target.value }))}
                            style={{ width: '120px', fontSize: '0.78rem', padding: '0.3rem 0.5rem' }}
                          />
                          <button
                            type="button"
                            onClick={() => handleVerifyTx(tx)}
                            disabled={submittingId === tx.id}
                            className="btn-primary btn-sm"
                            style={{ padding: '0.3rem 0.65rem', fontSize: '0.75rem' }}
                          >
                            {submittingId === tx.id ? '...' : isVerified ? 'Update' : 'Confirm'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
