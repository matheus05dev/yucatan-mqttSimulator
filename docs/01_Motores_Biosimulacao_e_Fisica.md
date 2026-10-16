# 01 — Motores de Biosimulação Climática, Travas Físicas & Precisão Temporal

Este documento detalha o funcionamento matemático e estocástico do Gêmeo Digital em [`simulator.py`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py), projetado para gerar curvas meteorológicas realistas e testar o cálculo de sensação térmica (Rothfusz), ponto de orvalho (Magnus-Tetens) e tendência barométrica (Zambretti) na **Yucatan API**.

---

## 🌦️ 1. Os 4 Motores de Biosimulação (Passeio Aleatório Direcionado)

Em vez de gerar números aleatórios desconexos a cada ciclo (o que produziria gráficos serrilhados irreais onde a temperatura salta de `15°C` para `35°C` em 10 segundos), o simulador modela o clima como um **Processo Estocástico de Markov / Passeio Aleatório com Deriva (*Random Walk with Drift*)**:

$$X_{t+1} = \text{ clamp}\big(X_t + \Delta X_t, \, X_{\min}, \, X_{\max}\big)$$

Onde o estado no instante $t+1$ depende diretamente do estado anterior $X_t$ somado a uma perturbação controlada $\Delta X_t$ específica de cada perfil climático:

| Modo no Menu | Estado Inicial ($T_0, RH_0, L_0, C_0$) | Equações de Transição por Ciclo ($\Delta t = 10\text{s}$) | Fenômeno Meteorológico Emulado |
| :--- | :--- | :--- | :--- |
| **1. ☀️ Estável e Agradável** | $T = 25.0^\circ\text{C}$<br/>$RH = 60\%$<br/>$L = 80\%$, $C = 0\text{mm}$ | $\Delta T \sim \mathcal{U}(-0.5, +0.5)$<br/>$\Delta RH \sim \mathcal{U}_{\mathbb{Z}}(-2, +2)$<br/>$\Delta L \sim \mathcal{U}_{\mathbb{Z}}(-3, +3)$ | Dia típico de céu claro com micro-oscilações térmicas naturais em torno do equilíbrio. |
| **2. 🌧️ Chovendo** | $T = 22.0^\circ\text{C}$<br/>$RH = 90\%$<br/>$L = 30\%$, $C = 5.0\text{mm}$ | $\Delta T \sim \mathcal{U}(-0.3, +0.1)$ *(deriva negativa)*<br/>$\Delta RH \sim \mathcal{U}_{\mathbb{Z}}(-1, +3)$ *(saturação)*<br/>$\Delta L \sim \mathcal{U}_{\mathbb{Z}}(-5, 0)$ *(escurecimento)*<br/>$\Delta C \sim \mathcal{U}(+1.0, +5.5\text{mm})$ *(acumulativo)* | Passagem de tempestade: a cobertura de nuvens reduz a luz a zero, a umidade trava perto de $100\%$ e o pluviômetro acumula lâmina d'água. |
| **3. ❄️ Frio Intenso** | $T = 12.0^\circ\text{C}$<br/>$RH = 45\%$<br/>$L = 50\%$, $C = 0\text{mm}$ | $\Delta T \sim \mathcal{U}(-0.2, +0.2)$<br/>$\Delta RH \sim \mathcal{U}_{\mathbb{Z}}(-1, +1)$ | Massa de ar polar seca e estável (testa o limiar $< 26.7^\circ\text{C}$ onde a Regressão de Rothfusz iguala Sensação Térmica à Temperatura real). |
| **4. 🌡️ Quente Esfriando** | $T = 35.0^\circ\text{C}$<br/>$RH = 40\%$<br/>$L = 90\%$, $C = 0\text{mm}$ | Se $T > 18^\circ\text{C}: \Delta T \sim -\mathcal{U}(0.5, 1.5)$<br/>$\Delta RH \sim \mathcal{U}_{\mathbb{Z}}(+1, +4)$<br/>$\Delta L \sim -\mathcal{U}_{\mathbb{Z}}(1, 3)$ | Entrada brusca de frente fria após tarde escaldante: testa a transição do *Heat Index* elevado para queda térmica com subida rápida do Ponto de Orvalho. |

* **Dinâmica Comum de Pressão e Gases (Linhas 258–263)**:
  * **Pressão Barométrica (`pressao`)**: Oscila continuamente com $\Delta P \sim \mathcal{U}_{\mathbb{Z}}(-2, +2)\text{ hPa}$ em torno de `1013 hPa`.
  * **Sensor MQ-135 (`gas`)**: Opera com distribuição discreta `random.choice([0, 0, 0, random.randint(10, 50)])` ($75\%$ de chance de ar limpo `0` e $25\%$ de chance de detectar traços voláteis entre `10` e `50 Ω`).

---

## 🛡️ 2. Limitadores de Realidade Física (*Clamping*)

Para garantir que o passeio aleatório nunca produza estados absurdos ao rodar por horas seguidas (e que sempre passe na proposição $P_5$ de `SENSOR_LIMITS` da API), as linhas 254–260 aplicam funções `min/max` (*Clamping*) a cada iteração:

```python
state["temperatura"] = max(-10.0, min(50.0, state["temperatura"]))
state["umidade"]     = max(0,     min(100,  state["umidade"]))
state["luz_pct"]     = max(0,     min(100,  state["luz_pct"]))
state["pressao"]     = max(900,   min(1100, state["pressao"]))
```

---

## ⏱️ 3. Engenharia de Precisão no Nonce (`time.time_ns()`)

Um problema clássico ao emular código C/C++ em Python é a conversão de timestamps em ponto flutuante (`float` IEEE 754 de 64 bits via `time.time() * 1000`), que pode introduzir imprecisões de arredondamento na mantissa.

Na linha 307 de [`simulator.py`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py#L307), o simulador replica exatamente o comportamento inteiro de 64 bits do `gettimeofday(&tv, NULL)` do ESP32 usando o contador monotônico de nanosegundos do kernel Python 3.12 com divisão inteira (`//`):

```python
# Extração inteira pura em milissegundos (sem ponto flutuante IEEE-754)
nonce = time.time_ns() // 1_000_000
```

Em seguida, todas as grandezas são convertidas para `int` (espelhando o cast inteiro do `estacao.cpp`) antes de montar a string canônica do `HMAC-SHA256`:

```python
texto_base_mqtt = f"{station_id}|{nonce}|{payload['temperatura']}|{payload['umidade']}|{payload['luz_pct']}|{payload['pressao']}|{payload['gas']}|{payload['chuva_mm']}"
```
Isso garante 100% de paridade criptográfica com a verificação executada em `app/stations/mqtt.py` no backend.
