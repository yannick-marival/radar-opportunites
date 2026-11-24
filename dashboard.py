"""
Dashboard CRM web local avec Flask.
Interface moderne en mode sombre avec Tailwind CSS.
"""
import math
from urllib.parse import urlsplit

from flask import Flask, render_template_string, request, jsonify
import database

app = Flask(__name__)
# Autoescape: les valeurs ne sont insérées que dans du texte ou des attributs
# HTML entre guillemets doubles, jamais dans du JavaScript (voir data-*).
app.jinja_env.autoescape = True


def safe_url(url) -> str:
    """Seulement http(s) avec un hôte; sinon '#' (bloque javascript:, data:...)."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return "#"
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return parts.geturl()
    return "#"


def parse_revenue(value):
    """Revenu valide: nombre fini >= 0 (refuse nan, inf, booléens, texte)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def money(value) -> str:
    """Affichage d'un montant: 0.00 pour NULL ou valeur non finie."""
    number = parse_revenue(value)
    return f"{number:.2f}" if number is not None else "0.00"


app.jinja_env.filters["safe_url"] = safe_url
app.jinja_env.filters["money"] = money

# Liste blanche des statuts autorisés (validation)
ALLOWED_STATUSES = ['Nouveau', 'À vérifier', 'Contacté', 'En discussion', 'Gagné', 'Perdu']

# Template HTML avec Tailwind CSS en CDN
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>🎯 Radar d'Opportunités CRM</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script>
        tailwind.config = {
            darkMode: 'class',
            theme: {
                extend: {
                    colors: {
                        dark: {
                            bg: '#0f172a',
                            card: '#1e293b',
                            border: '#334155'
                        }
                    }
                }
            }
        }
    </script>
    <style>
        body { background-color: #0f172a; }
        .toast {
            position: fixed;
            top: 20px;
            right: 20px;
            z-index: 9999;
            animation: slideIn 0.3s ease-out;
        }
        @keyframes slideIn {
            from { transform: translateX(100%); opacity: 0; }
            to { transform: translateX(0); opacity: 1; }
        }
    </style>
</head>
<body class="text-gray-100">
    <!-- Header -->
    <header class="bg-dark-card border-b border-dark-border">
        <div class="container mx-auto px-6 py-4">
            <h1 class="text-3xl font-bold">🎯 Radar d'Opportunités CRM</h1>
            <p class="text-gray-400 mt-1">Gestion des opportunités commerciales multi-plateformes</p>
        </div>
    </header>

    <main class="container mx-auto px-6 py-8">
        <!-- KPIs -->
        <div class="grid grid-cols-1 md:grid-cols-6 gap-4 mb-8">
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Total Opportunités</div>
                <div class="text-3xl font-bold mt-2">{{ stats.total }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">À Contacter</div>
                <div class="text-3xl font-bold mt-2 text-yellow-400">{{ stats.nouveaux }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">À Vérifier</div>
                <div class="text-3xl font-bold mt-2 text-orange-400">{{ stats.a_verifier }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">En Cours</div>
                <div class="text-3xl font-bold mt-2 text-blue-400">{{ stats.en_cours }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Taux Conversion</div>
                <div class="text-3xl font-bold mt-2 text-green-400">{{ stats.taux_conversion }}%</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Revenu Total</div>
                <div class="text-3xl font-bold mt-2 text-green-500">{{ stats.total_revenue|money }} CHF</div>
            </div>
        </div>

        <!-- Filtres -->
        <div class="bg-dark-card rounded-lg p-6 border border-dark-border mb-6">
            <div class="flex flex-wrap gap-4">
                <select id="filterPlatform" class="bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100">
                    <option value="">Toutes les plateformes</option>
                    <option value="TikTok">TikTok</option>
                    <option value="Instagram">Instagram</option>
                    <option value="X">X/Twitter</option>
                    <option value="Reddit">Reddit</option>
                    <option value="HN">Hacker News</option>
                </select>
                <select id="filterStatus" class="bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100">
                    <option value="">Tous les statuts</option>
                    <option value="Nouveau">Nouveau</option>
                    <option value="À vérifier">À vérifier</option>
                    <option value="Contacté">Contacté</option>
                    <option value="En discussion">En discussion</option>
                    <option value="Gagné">Gagné</option>
                    <option value="Perdu">Perdu</option>
                </select>
                <button onclick="applyFilters()" class="bg-blue-600 hover:bg-blue-700 px-6 py-2 rounded font-medium">
                    Filtrer
                </button>
                <button onclick="location.reload()" class="bg-gray-600 hover:bg-gray-700 px-6 py-2 rounded font-medium">
                    Réinitialiser
                </button>
            </div>
        </div>

        <!-- Liste des opportunités -->
        <div id="opportunities-container" class="space-y-4">
            {% for opp in opportunities %}
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border hover:border-blue-500 transition">
                <div class="flex justify-between items-start mb-4">
                    <div>
                        <div class="flex items-center gap-3 mb-2">
                            <span class="text-2xl font-bold text-yellow-400">⭐ {{ opp.score }}/10</span>
                            {% if opp.audit_score and opp.confidence != 'unknown' %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium
                                {% if opp.confidence == 'high' %}bg-green-900 text-green-200
                                {% else %}bg-yellow-900 text-yellow-200{% endif %}">
                                👁️ Audit: {{ opp.audit_score }}/10
                                {% if opp.confidence == 'high' %}🟢{% else %}🟡{% endif %}
                            </span>
                            {% endif %}
                            {% if opp.status == 'À vérifier' and opp.review_reason %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium bg-orange-900 text-orange-200">
                                🔎 {{ opp.review_reason }}
                            </span>
                            {% endif %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium
                                {% if opp.platform == 'TikTok' %}bg-pink-900 text-pink-200
                                {% elif opp.platform == 'Instagram' %}bg-purple-900 text-purple-200
                                {% elif opp.platform == 'Reddit' %}bg-orange-900 text-orange-200
                                {% elif opp.platform == 'HN' %}bg-amber-900 text-amber-200
                                {% else %}bg-blue-900 text-blue-200{% endif %}">
                                {{ opp.platform }}
                            </span>
                            <span class="px-3 py-1 rounded-full text-sm bg-gray-700 text-gray-200">
                                {{ opp.niche }}
                            </span>
                        </div>
                        <h3 class="text-xl font-semibold mb-2">{{ opp.summary }}</h3>
                        <p class="text-gray-400 text-sm mb-2">
                            💰 {{ opp.monetization_type }} • {{ opp.estimated_value }}
                        </p>
                    </div>
                </div>

                <div class="bg-dark-bg rounded p-4 mb-4">
                    <p class="text-gray-300 text-sm">{{ opp.original_text[:300] }}{% if opp.original_text|length > 300 %}...{% endif %}</p>
                </div>

                <div class="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
                    <a href="{{ opp.url|safe_url }}" target="_blank" rel="noopener noreferrer"
                       class="bg-blue-600 hover:bg-blue-700 px-4 py-2 rounded font-medium text-center">
                        1. 🔗 Ouvrir le post
                    </a>
                    <button type="button" class="js-copy bg-green-600 hover:bg-green-700 px-4 py-2 rounded font-medium"
                            data-kind="reply" data-text="{{ opp.suggested_reply }}">
                        2. 📝 Copier Réponse
                    </button>
                    <button type="button" class="js-copy bg-purple-600 hover:bg-purple-700 px-4 py-2 rounded font-medium"
                            data-kind="dm" data-text="{{ opp.dm_closing_script }}">
                        3. 💬 Copier Script DM
                    </button>
                </div>

                <div class="flex gap-4 items-center">
                    <select class="js-status bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100"
                            data-id="{{ opp.id }}">
                        <option value="Nouveau" {% if opp.status == 'Nouveau' %}selected{% endif %}>🆕 Nouveau</option>
                        <option value="À vérifier" {% if opp.status == 'À vérifier' %}selected{% endif %}>🔎 À vérifier</option>
                        <option value="Contacté" {% if opp.status == 'Contacté' %}selected{% endif %}>📧 Contacté</option>
                        <option value="En discussion" {% if opp.status == 'En discussion' %}selected{% endif %}>💬 En discussion</option>
                        <option value="Gagné" {% if opp.status == 'Gagné' %}selected{% endif %}>✅ Gagné</option>
                        <option value="Perdu" {% if opp.status == 'Perdu' %}selected{% endif %}>❌ Perdu</option>
                    </select>

                    <div class="flex items-center gap-2">
                        <label class="text-gray-400 text-sm">Revenu:</label>
                        <input type="number" min="0" step="0.01"
                               value="{{ opp.revenue|money }}"
                               data-id="{{ opp.id }}"
                               class="js-revenue bg-dark-bg border border-dark-border rounded px-3 py-2 w-32 text-gray-100"
                               placeholder="0.00">
                        <span class="text-gray-400 text-sm">CHF</span>
                    </div>
                </div>
            </div>
            {% endfor %}

            {% if not opportunities %}
            <div class="text-center py-12 text-gray-400">
                <p class="text-xl">Aucune opportunité trouvée</p>
                <p class="mt-2">Lancez le radar pour collecter des opportunités</p>
            </div>
            {% endif %}
        </div>
    </main>

    <script>
        // Aucune donnée n'est insérée dans le JavaScript: elle est lue dans
        // les attributs data-* (échappés par Jinja) via dataset.
        document.addEventListener('click', (event) => {
            const button = event.target.closest('.js-copy');
            if (button) copyToClipboard(button.dataset.kind, button.dataset.text);
        });
        document.querySelectorAll('.js-status').forEach((el) => {
            el.addEventListener('change', () => updateStatus(el.dataset.id, el.value));
        });
        document.querySelectorAll('.js-revenue').forEach((el) => {
            el.addEventListener('change', () => updateRevenue(el.dataset.id, el.value));
        });

        function copyToClipboard(type, text) {
            navigator.clipboard.writeText(text).then(() => {
                showToast(`${type === 'reply' ? 'Réponse' : 'Script DM'} copié !`, 'success');
            }).catch(err => {
                showToast('Erreur de copie', 'error');
            });
        }

        function showToast(message, type) {
            const toast = document.createElement('div');
            toast.className = `toast px-6 py-3 rounded-lg shadow-lg ${type === 'success' ? 'bg-green-600' : 'bg-red-600'} text-white`;
            toast.textContent = message;
            document.body.appendChild(toast);
            setTimeout(() => toast.remove(), 3000);
        }

        async function updateStatus(oppId, status) {
            try {
                const response = await fetch(`/api/opportunity/${oppId}/status`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({status})
                });
                if (response.ok) {
                    showToast('Statut mis à jour', 'success');
                    setTimeout(() => location.reload(), 1000);
                }
            } catch (err) {
                showToast('Erreur de mise à jour', 'error');
            }
        }

        async function updateRevenue(oppId, revenue) {
            try {
                const response = await fetch(`/api/opportunity/${oppId}/revenue`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({revenue: revenue})
                });
                if (response.ok) {
                    showToast('Revenu mis à jour', 'success');
                    setTimeout(() => location.reload(), 1000);
                } else {
                    showToast('Revenu invalide (nombre positif attendu)', 'error');
                }
            } catch (err) {
                showToast('Erreur de mise à jour', 'error');
            }
        }

        function applyFilters() {
            const platform = document.getElementById('filterPlatform').value;
            const status = document.getElementById('filterStatus').value;
            const params = new URLSearchParams();
            if (platform) params.set('platform', platform);
            if (status) params.set('status', status);
            window.location.search = params.toString();
        }
    </script>
</body>
</html>
"""


@app.route('/')
def index():
    """Page principale du dashboard."""
    # Récupération des filtres
    platform = request.args.get('platform', None)
    status = request.args.get('status', None)

    # Chargement des données
    opportunities = database.get_all_opportunities(platform=platform, status=status)
    stats = database.get_stats()

    return render_template_string(
        HTML_TEMPLATE,
        opportunities=opportunities,
        stats=stats
    )


@app.route('/api/opportunity/<int:opp_id>/status', methods=['POST'])
def update_status(opp_id):
    """API pour mettre à jour le statut d'une opportunité."""
    data = request.get_json(silent=True)
    new_status = data.get('status') if isinstance(data, dict) else None

    # Validation: statut obligatoire et dans la liste blanche
    if not new_status:
        return jsonify({'error': 'Status manquant'}), 400

    if new_status not in ALLOWED_STATUSES:
        return jsonify({'error': f'Statut invalide. Autorisés: {ALLOWED_STATUSES}'}), 400

    try:
        database.update_opportunity_status(opp_id, new_status)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)[:100]}), 500


@app.route('/api/opportunity/<int:opp_id>/revenue', methods=['POST'])
def update_revenue(opp_id):
    """API pour mettre à jour le revenu d'une opportunité."""
    data = request.get_json(silent=True)
    revenue = data.get('revenue') if isinstance(data, dict) else None

    # Validation: nombre fini >= 0 (float('nan') et float('inf') passaient)
    revenue_float = parse_revenue(revenue)
    if revenue_float is None:
        return jsonify({'error': 'Revenu invalide (nombre fini, positif ou nul)'}), 400

    try:
        database.update_opportunity_revenue(opp_id, revenue_float)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)[:100]}), 500


def main():
    """Lance le serveur Flask."""
    print("""
╔══════════════════════════════════════════════════════╗
║  🎯 DASHBOARD CRM - Radar d'Opportunités           ║
╚══════════════════════════════════════════════════════╝

✨ Serveur démarré sur: http://127.0.0.1:5000
👉 Ouvrez ce lien dans votre navigateur

Appuyez sur Ctrl+C pour arrêter
""")
    app.run(host='127.0.0.1', port=5000, debug=False)


if __name__ == '__main__':
    main()
