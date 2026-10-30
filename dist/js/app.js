/* Tabulation App - Application Logic */

// Configuration
// When running in Tauri, use the proxy command; otherwise use direct backend URL
const IS_TAURI = window.__TAURI__; // Tauri injects this global

// State
let currentUser = null;
let isAuthenticated = false;

// Utility Functions
function showElement(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove('hidden');
}

function hideElement(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add('hidden');
}

function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.style.cssText = `
        position: fixed;
        top: 20px;
        right: 20px;
        padding: 15px 25px;
        background: ${type === 'success' ? '#28a745' : type === 'danger' ? '#dc3545' : '#17a2b8'};
        color: white;
        border-radius: 4px;
        z-index: 9999;
        animation: fadeIn 0.3s ease-out;
    `;
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 3000);
}

// Tauri API Proxy Helper
async function tauriProxy(method, url, body = null) {
    if (IS_TAURI) {
        // Use Tauri's invoke to call the proxy_api command
        try {
            const result = await window.__TAURI__.core.invoke('proxy_api', {
                method: method,
                url: url,
                body: body ? JSON.stringify(body) : null
            });
            return result;
        } catch (error) {
            console.error('Tauri proxy error:', error);
            throw error;
        }
    } else {
        // Fallback to direct fetch for browser development
        const response = await fetch(url, {
            method: method,
            headers: {'Content-Type': 'application/json'},
            body: body ? JSON.stringify(body) : null
        });
        return await response.json();
    }
}

// Backend Health Check
async function checkBackend() {
    try {
        const result = await tauriProxy('GET', 'http://127.0.0.1:2260/health');
        const statusEl = document.getElementById('backend-status');
        if (statusEl) {
            statusEl.innerHTML = '<span class="status-indicator status-online"></span> Connected';
        }
    } catch (error) {
        const statusEl = document.getElementById('backend-status');
        if (statusEl) {
            statusEl.innerHTML = '<span class="status-indicator status-offline"></span> Offline';
        }
    }
}

// Authentication
async function login(username, password) {
    try {
        const data = await tauriProxy('POST', 'http://127.0.0.1:2260/login', {username, password});
        
        if (data) {
            currentUser = data.user;
            isAuthenticated = true;
            showToast('Login successful!', 'success');
            
            // Show appropriate panel based on role
            if (currentUser.role === 'admin') {
                showElement('admin-dashboard');
                hideElement('login-panel');
                loadAdminData();
            } else {
                showElement('judge-interface');
                hideElement('login-panel');
                loadJudgeData();
            }
        } else {
            showToast('Login failed. Check credentials.', 'danger');
        }
    } catch (error) {
        showToast('Connection error. Is the backend running?', 'danger');
    }
}

function logout() {
    currentUser = null;
    isAuthenticated = false;
    // Dashboard remains visible - it's public
    hideElement('judge-interface');
    hideElement('login-panel');
    showToast('Logged out successfully', 'info');
}

// Admin Dashboard Functions
async function loadAdminData() {
    // Load events, judges, competitors data
    showToast('Loading admin data...', 'info');
}

async function createEvent(eventData) {
    try {
        const result = await tauriProxy('POST', 'http://127.0.0.1:2260/events', eventData);
        if (result) {
            showToast('Event created successfully!', 'success');
            document.getElementById('event-name').value = '';
            document.getElementById('event-date').value = '';
        } else {
            showToast('Failed to create event', 'danger');
        }
    } catch (error) {
        showToast('Connection error', 'danger');
    }
}

async function registerCompetitor(competitorData) {
    try {
        const result = await tauriProxy('POST', 'http://127.0.0.1:2260/competitors', competitorData);
        if (result) {
            showToast('Competitor registered!', 'success');
        } else {
            showToast('Registration failed', 'danger');
        }
    } catch (error) {
        showToast('Connection error', 'danger');
    }
}

async function addJudge(judgeData) {
    try {
        const result = await tauriProxy('POST', 'http://127.0.0.1:2260/judges', judgeData);
        if (result) {
            showToast('Judge added!', 'success');
        } else {
            showToast('Failed to add judge', 'danger');
        }
    } catch (error) {
        showToast('Connection error', 'danger');
    }
}

async function loadRankings() {
    try {
        const rankings = await tauriProxy('GET', 'http://127.0.0.1:2260/rankings');
        renderRankings(rankings);
    } catch (error) {
        console.error('Failed to load rankings', error);
    }
}

function renderRankings(rankings) {
    const container = document.getElementById('rankings-list');
    if (!container) return;
    
    container.innerHTML = '';
    rankings.forEach((item, index) => {
        const rankClass = index < 3 ? `rank-${index + 1}` : '';
        container.innerHTML += `
            <div class="ranking-item">
                <span class="rank-badge ${rankClass}">${index + 1}</span>
                <div>
                    <strong>${item.name}</strong>
                    <div style="font-size: 0.9rem; color: #666;">
                        Total Score: ${item.totalScore}
                    </div>
                </div>
            </div>
        `;
    });
}

// Judge Interface Functions
async function loadJudgeData() {
    showToast('Loading judge interface...', 'info');
    
    // Load criteria
    try {
        const criteria = await tauriProxy('GET', 'http://127.0.0.1:2260/criteria');
        renderCriteria(criteria);
    } catch (error) {
        console.error('Failed to load criteria', error);
    }
    
    // Load competitors
    try {
        const competitors = await tauriProxy('GET', 'http://127.0.0.1:2260/competitors');
        renderCompetitorSelector(competitors);
    } catch (error) {
        console.error('Failed to load competitors', error);
    }
}

function renderCriteria(criteria) {
    const container = document.getElementById('criteria-grid');
    if (!container) return;
    
    container.innerHTML = '';
    criteria.forEach(criterion => {
        container.innerHTML += `
            <div class="criteria-card">
                <h4>${criterion.name}</h4>
                <p style="font-size: 0.9rem; color: #666;">${criterion.description || ''}</p>
                <input type="number" class="score-input" 
                       data-criterion="${criterion.id}" 
                       min="0" max="10" step="0.1"
                       placeholder="Score">
            </div>
        `;
    });
}

function renderCompetitorSelector(competitors) {
    const selector = document.getElementById('competitor-select');
    if (!selector) return;
    
    selector.innerHTML = '<option value="">Select Competitor</option>';
    competitors.forEach(comp => {
        selector.innerHTML += `<option value="${comp.id}">${comp.name}</option>`;
    });
}

async function submitScore(competitorId, scores) {
    const confirmation = confirm(
        `Confirm scores for competitor #${competitorId}?

` +
        Object.entries(scores).map(([k, v]) => `${k}: ${v}`).join(', ')
    );
    
    if (confirmation) {
        try {
            const result = await tauriProxy('POST', 'http://127.0.0.1:2260/scores', {competitorId, scores});
            if (result) {
                showToast('Scores submitted successfully!', 'success');
                document.querySelectorAll('.score-input').forEach(input => {
                    input.value = '';
                });
            } else {
                showToast('Failed to submit scores', 'danger');
            }
        } catch (error) {
            showToast('Connection error', 'danger');
        }
    }
}

// Event Listeners

// Login as Admin button handler
document.getElementById('login-as-admin-btn').addEventListener('click', () => {
    showElement('login-panel');
    // Dashboard remains visible - it's public
});


// Login as Judge button handler - judge interface is public
document.getElementById('login-as-judge-btn').addEventListener('click', () => {
    showElement('judge-interface');
    hideElement('login-panel');
    hideElement('admin-dashboard');
});

document.addEventListener('DOMContentLoaded', () => {
    

// Sidebar Navigation Handler - WITH DEBUG
console.log('DOM Loaded!');
document.querySelectorAll('.sidebar-link').forEach(link => {
    console.log('Found link:', link.id);
    link.addEventListener('click', (e) => {
        e.preventDefault();
        console.log('Click on:', link.id);
        
        // Remove active class from all links
        document.querySelectorAll('.sidebar-link').forEach(l => l.classList.remove('active'));
        
        // Add active class to clicked link
        link.classList.add('active');
        
        // Navigate to the page
        const page = link.id.replace('nav-', '');
        console.log('Navigating to:', page);
        navigateToPage(page);
    });
});


    
    // Sidebar navigation
    document.querySelectorAll('.sidebar-link').forEach(link => {
        link.addEventListener('click', () => {
            // Update active state
            document.querySelectorAll('.sidebar-link').forEach(l => l.classList.remove('active'));
            link.classList.add('active');
            
            // Navigate to the selected page
            const page = link.dataset.page;
            navigateToPage(page);
        });
    });
    
    function navigateToPage(page) {
        // Hide all content sections
        hideElement('login-panel');
        hideElement('admin-dashboard');
        hideElement('judge-interface');
        
        // Show appropriate section based on page
        switch(page) {
            case 'dashboard':
                // Show dashboard (default view)
                break;
            case 'judges':
                showElement('judge-interface');
                loadJudgeData();
                break;
            case 'rounds':
                showToast('Rounds management - coming soon', 'info');
                break;
            case 'candidates':
                showToast('Candidates management - coming soon', 'info');
                break;
            case 'settings':
                showToast('Settings - coming soon', 'info');
                break;
        }
    }


    // Backend health check
    checkBackend();
    setInterval(checkBackend, 5000);
    
    // Login form
    const loginBtn = document.getElementById('login-btn');
    if (loginBtn) {
        loginBtn.addEventListener('click', () => {
            const username = document.getElementById('admin-user').value;
            const password = document.getElementById('admin-pass').value;
            login(username, password);
        });
    }
    
    // Logout button
    const logoutBtn = document.getElementById('logout-btn');
    if (logoutBtn) {
        logoutBtn.addEventListener('click', logout);
    }
    
    // Create event form
    const createEventBtn = document.getElementById('create-event-btn');
    if (createEventBtn) {
        createEventBtn.addEventListener('click', () => {
            const eventData = {
                name: document.getElementById('event-name').value,
                date: document.getElementById('event-date').value,
                rounds: JSON.parse(document.getElementById('event-rounds').value || '[]')
            };
            createEvent(eventData);
        });
    }
    
    // Register competitor form
    const registerCompBtn = document.getElementById('register-competitor-btn');
    if (registerCompBtn) {
        registerCompBtn.addEventListener('click', () => {
            const competitorData = {
                name: document.getElementById('comp-name').value,
                number: document.getElementById('comp-number').value,
                event_id: document.getElementById('comp-event').value
            };
            registerCompetitor(competitorData);
        });
    }
    
    // Add judge form
    const addJudgeBtn = document.getElementById('add-judge-btn');
    if (addJudgeBtn) {
        addJudgeBtn.addEventListener('click', () => {
            const judgeData = {
                name: document.getElementById('judge-name').value,
                email: document.getElementById('judge-email').value
            };
            addJudge(judgeData);
        });
    }
    
    // Submit score button (judge interface)
    const submitScoreBtn = document.getElementById('submit-score-btn');
    if (submitScoreBtn) {
        submitScoreBtn.addEventListener('click', () => {
            const competitorId = document.getElementById('competitor-select').value;
            if (!competitorId) {
                showToast('Please select a competitor', 'danger');
                return;
            }
            
            const scores = {};
            document.querySelectorAll('.score-input').forEach(input => {
                const criterionId = input.dataset.criterion;
                const score = parseFloat(input.value);
                if (!isNaN(score)) {
                    scores[criterionId] = score;
                }
            });
            
            if (Object.keys(scores).length === 0) {
                showToast('Please enter at least one score', 'danger');
                return;
            }
            
            submitScore(competitorId, scores);
        });
    }
    
    // Load rankings periodically
    setInterval(loadRankings, 10000);
});


// Scoring Criteria Management
let criteria = [];

function addCriteria() {
    const name = document.getElementById('criteria-name').value;
    const weight = document.getElementById('criteria-weight').value;
    const description = document.getElementById('criteria-description').value;
    
    if (!name || !weight) {
        showToast('Please fill in criteria name and weight', 'error');
        return;
    }
    
    const criterion = {
        id: Date.now(),
        name: name,
        weight: parseInt(weight),
        description: description
    };
    
    criteria.push(criterion);
    renderCriteriaList();
    
    // Clear form
    document.getElementById('criteria-name').value = '';
    document.getElementById('criteria-weight').value = '';
    document.getElementById('criteria-description').value = '';
}

function renderCriteriaList() {
    const container = document.getElementById('criteria-items');
    container.innerHTML = '';
    
    criteria.forEach(c => {
        const item = document.createElement('div');
        item.className = 'criteria-item';
        item.innerHTML = `
            <strong>${c.name}</strong> - Weight: ${c.weight}%
            <p>${c.description || 'No description'}</p>
            <button class="btn btn-small btn-danger" onclick="removeCriteria(${c.id})">Remove</button>
        `;
        container.appendChild(item);
    });
}

function removeCriteria(id) {
    criteria = criteria.filter(c => c.id !== id);
    renderCriteriaList();
}

// Event listener for add criteria button
document.getElementById('add-criteria-btn').addEventListener('click', addCriteria);
