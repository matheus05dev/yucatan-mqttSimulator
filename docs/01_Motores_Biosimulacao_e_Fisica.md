# 01 — Motores de Biosimulação Climática, Travas Físicas & Suíte de Testes da API

Este documento detalha o funcionamento matemático e estocástico do Gêmeo Digital em [`simulator.py`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py), projetado para gerar curvas meteorológicas realistas e testar o cálculo de sensação térmica (Rothfusz), ponto de orvalho (Magnus-Tetens), tendência barométrica (Zambretti Nowcasting) e endpoints de cluster na **Yucatan API**.

---

## 🌦️ 1. Os 12 Motores de Biosimulação (Passeio Aleatório Direcionado & Equações)

Em vez de gerar números aleatórios desconexos a cada ciclo (o que produziria ruído estatístico não físico), o simulador modela o clima como um **Processo Estocástico de Markov / Passeio Aleatório com Deriva (*Random Walk with Drift*)**:

$$X_{t+1} = \text{clamp}\big(X_t + \Delta X_t, \, X_{\min}, \, X_{\max}\big)$$

| Opção no Menu | Modo / Fenômeno Meteorológico | Estado Inicial ($T_0, RH_0, P_0, L_0, C_0$) | Dinâmica Matemática por Ciclo | Efeito Esperado na API / Front (Badge/Zambretti) |
| :---: | :--- | :--- | :--- | :--- |
| **`1`** | **☀️ Estável e Agradável** | $25^\circ\text{C}, 60\%, 1013\text{hPa}, 80\%, 0\text{mm}$ | $\Delta T \sim \mathcal{U}(-0.4, 0.4)$, $\Delta RH \sim \mathcal{U}(-2, 2)$ | 🟢 `Tempo Constante e estável nas próximas 4 horas` |
| **`2`** | **🌧️ Ciclo Dinâmico da Chuva** | $25^\circ\text{C}, 65\%, 1016\text{hPa}, 85\%, 0\text{mm}$ | Ciclo de 4 fases (Iminente $\rightarrow$ Chega $\rightarrow$ Passa $\rightarrow$ Sol) | Transição completa de Zambretti: Fechando ➔ Chuva Forte ➔ Cessando ➔ Sol 🟢 |
| **`3`** | **❄️ Frio Polar Seco** | $10.5^\circ\text{C}, 36\%, 1022\text{hPa}, 55\%, 0\text{mm}$ | Alta pressão estável, ponto de orvalho baixo | 🟢 Rothfusz: Heat Index = Temperatura ($T < 26.7^\circ\text{C}$) |
| **`4`** | **🌡️ Frente Fria Chegando** | $36^\circ\text{C}, 38\%, 1011\text{hPa}, 92\%, 0\text{mm}$ | Se $T > 17.5^\circ\text{C}$, $\Delta T \sim -\mathcal{U}(0.7, 1.6)$ | 🟡 Queda térmica brusca e transição rápida de orvalho |
| **`5`** | **⚡ Alerta: Temporal Severo & Trovoada** | $26.5^\circ\text{C}, 86\%, 1014\text{hPa}, 35\%, 1.5\text{mm}$ | $\Delta P \sim -[2, 4]\text{hPa}$ até $984$, $\Delta C \sim \mathcal{U}(6, 18)$ | 🔴 `Alerta: Temporal severo e trovoada IMINENTE nas próximas 1 a 2h!` |
| **`6`** | **🔥 Onda de Calor Extrema (Heat Index)** | $39^\circ\text{C}, 78\%, 1012\text{hPa}, 98\%, 0\text{mm}$ | $T \in [38, 42.5]^\circ\text{C}$, $RH \in [74, 86]\%$ | ⚠️ Heat Index $> 52^\circ\text{C}$ (Alerta Crítico de Hipertermia) |
| **`7`** | **☣️ Pico de Gases / Incêndio (MQ-135)** | $31^\circ\text{C}, 42\%, 1012\text{hPa}, 60\%, 280\text{ppm}$ | Gás oscila entre $240$ e $440\text{ ppm}$ | ☣️ Card de Alerta de Toxicidade e Qualidade do Ar |
| **`8`** | **🌤️ Pós-Chuva / Melhora Rápida** | $19.5^\circ\text{C}, 92\%, 1006\text{hPa}, 35\%, 35\text{mm}$ | $\Delta P \sim +[2, 4]\text{hPa}$ até $1024$, $\Delta C = 0$, $RH \downarrow$ | 🟢 `Melhora rápida do tempo / Tempo Seco e Bom predominando!` |
| **`9`** | **🌙 Sereno Noturno & Orvalho Saturado** | $16^\circ\text{C}, 97\%, 1014\text{hPa}, 0\%, 0\text{mm}$ | $Luz = 0\%$, $T \approx T_{\text{dew}} \approx 16^\circ\text{C}$ | 🟣 `Tempo úmido e sereno noturno típico (Sem chuva iminente)` |
| **`10`** | **🌐 Enxame Heterogêneo (Multi-Bioma)** | Cada nó do cluster simula um bioma oposto | 🏖️ Praia ($32.5^\circ\text{C}$), 🏔️ Serra ($13^\circ\text{C}$), ⛈️ Tempestade, 🏭 Indústria | 🛰️ Teste Oficial de `GET /stations/cluster/current` e Aba 03 |
| **`11`** | **🔄 Ciclo Diurno Acelerado 24h** | Modelagem Senoidal Contínua de 24h | $T(h) = 24 + 8.5\sin(\frac{h-9}{12}\pi)$, $RH$ invertido | 📈 Traçado contínuo dia/noite na Aba 02 — Histórico |
| **`12`** | **🛡️ Limites Extremos (Edge Cases P5)** | $48.5^\circ\text{C}, 98\%, 920\text{hPa}, 100\%, 440\text{mm}, 620\text{ppm}$ | Teste no limiar da validação física de sensores | 🛡️ Validação da robustez sem quebra da API e da UI |
| **`13`** | **🌧️ Chuva com Queda Térmica (Alerta Frio)** | $22.5^\circ\text{C}, 92\%, 1012\text{hPa}, 28\%, 16\text{mm}$ | Desce suavemente até patamar entre $7.2^\circ\text{C}$ e $9.4^\circ\text{C}$ com chuva contínua | 🥶 Dispara Alerta de Frio e Enxurrada na API |
| **`14`** | **🛰️ Fusão Solo-Satélite Live** | Dados reais do Satélite/Radar (Yucatan API / Open-Meteo) | Conecta telemetria de solo ao radar contemporâneo de Sorocaba com taxa de bancada | 🛰️ Validação Bimodal de 98% na Defesa Civil (`esp32_bmp280,openweather_satellite`) |

---

## ⏱️ 2. Cadência Configurável de Telemetria

Para agilizar o desenvolvimento do front-end sem precisar esperar 10 segundos entre cada atualização de gráfico, o simulador introduz cadência dinâmica:
* **[1] Modo Turbo (2.0s)**: Ideal para testar a renderização do WebSocket e transições fluidas no React.
* **[2] Modo Acelerado (5.0s)**: Equilibra rapidez com consumo moderado de CPU/banco.
* **[3] Modo Padrão (10.0s)**: Cadência oficial do hardware físico ESP32.
* **[C] Customizado**: Permite configurar qualquer intervalo em segundos.

---

## 🛡️ 3. Limitadores de Realidade Física (*Clamping*)

Para garantir que o passeio aleatório nunca produza estados absurdos e sempre passe na proposição $P_5$ de `SENSOR_LIMITS` da API, aplicam-se limitadores a cada iteração:

```python
state["temperatura"] = max(-35.0, min(55.0, state["temperatura"]))
state["umidade"]     = max(0,     min(100,  state["umidade"]))
state["luz_pct"]     = max(0,     min(100,  state["luz_pct"]))
state["pressao"]     = max(905,   min(1095, state["pressao"]))
state["chuva_mm"]    = max(0.0,   min(490.0, state["chuva_mm"]))
state["gas"]         = max(5,     min(950,  state["gas"]))
```

---

## 🔐 4. Engenharia de Precisão no Nonce (`time.time_ns()`)

O simulador preserva o cálculo monotônico inteiro de 64 bits do kernel Python 3.12:
```python
nonce = time.time_ns() // 1_000_000
```
Com a string canônica oficial do `HMAC-SHA256`:
```python
texto_base_mqtt = f"{station_id}|{nonce}|{payload['temperatura']}|{payload['umidade']}|{payload['luz_pct']}|{payload['pressao']}|{payload['gas']}|{payload['chuva_mm']}"
```
Garantindo **100% de paridade criptográfica** com a verificação executada no backend da **Yucatan API**.

---

## 🧮 5. Emulação do Sensor Físico BMP280 & Redução Barométrica (QFE)

Seguindo as normas da **OMM (Organização Meteorológica Mundial)** e da **ICAO (Aviação Civil)**, as estações em campo medem e transmitem exclusivamente a pressão absoluta local (**QFE**):
* O BMP280 físico na bancada opera sob a coluna de ar local de Sorocaba/SP (~625m no campus UNIP), aplicando uma taxa média de redução de **`-70 hPa`** em relação ao nível do mar:
  $$\text{QFE} = \text{QNH} - 70.0 + \text{ruído}_{\text{ADC}}$$
* Para uma pressão sinótica padrão ao nível do mar de $1013.25\text{ hPa}$, o simulador entrega $943\text{ hPa}$ (idêntico ao sensor real do ESP32).
* A **Yucatan API** recebe o QFE, recupera a cota geométrica cadastrada da estação (`Station.elevation`) e reconstrói o **QNH** equivalente via Equação Hipsométrica Internacional para alimentar o motor de Nowcasting (Zambretti) e os gráficos da dashboard.
