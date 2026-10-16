# 02 — Base da Geolocalização no Simulador: Captura RF (`pywifi`), Filtro GDOP & `AES-256-GCM`

Este documento detalha como o [`simulator.py`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py#L49-L130) atua como um Gêmeo Digital fiel da camada de radiolocalização do ESP32, capturando sinais Wi-Fi reais da placa de rede do computador via **`pywifi`**, aplicando o filtro espacial contra diluição geométrica de precisão (**GDOP**) e cifrando o payload em **`AES-256-GCM`**.

---

## 📡 1. Por que `pywifi` Nativo em vez de `netsh wlan`?

Em sistemas Windows/Linux, abordagens amadoras tentam ler redes Wi-Fi fazendo *parsing* de texto do comando `netsh wlan show networks mode=bssid`. Essa abordagem falha em dois pontos críticos:
1. O Windows reporta a qualidade do sinal no `netsh` apenas em **porcentagem arbitrária ($0\text{–}100\%$)**, destruindo a escala logarítmica real em decibéis-miliwatt (`dBm`) exigida pela equação **FSPL** e pela **Google Geolocation API**.
2. O cache do `netsh` não força uma nova varredura física dos canais de RF se a interface já estiver conectada.

A função [`scan_windows_wifi()`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py#L49-L130) acessa diretamente a API WLAN nativa do Kernel (`wlanapi.dll` no Windows / `wpasupplicant` no Linux) através do `pywifi`:

```python
wifi = pywifi.PyWiFi()
iface = wifi.interfaces()[0]
iface.scan()
time.sleep(4) # Janela física para o rádio varrer todos os canais 2.4GHz e 5GHz
scan_results = iface.scan_results()
```
Cada objeto `net` retornado em `scan_results` entrega `net.bssid` (MAC bruto da antena) e `net.signal` (potência real em **`dBm` negativos**, ex.: `-54 dBm`).

---

## 📐 2. Base da Geolocalização & Filtro Espacial Contra Colapso de GDOP

Assim como no firmware C++ (`estacao.cpp`), o simulador prepara o vetor de BSSIDs para que o estimador de **Trilateração (OLS / WLS)** não sofra colapso geométrico.

### 2.1. O Problema das Redes Gêmeas na Matriz de Trilateração & Modelagem Vetorial
A topologia de RF que cerca a placa Wi-Fi é modelada como um **Dígrafo em Estrela Convergente** $G=(V, E)$, onde os vetores incidentes $\vec{v}_i = \vec{r}_0 - \vec{r}_i$ formam um **feixe concorrente com mesmo sentido** (apontam para o computador/ESP32). Para haver solução determinada em trilateração, as direções azimutais $\theta_i$ **jamais podem ser paralelas/colineares** ($\Delta\theta > 0$).

Pela equação de perda de caminho ($d_i = 10^{\frac{\text{TxPower}-\text{RSSI}_i}{10n}}$) e pela matriz de visada angular $H$, o erro horizontal da posição estimada é multiplicado pelo **HDOP ($\sqrt{\text{Tr}((H^T H)^{-1})}$)**.
Quando um mesmo roteador físico (residencial Dual-Band ou Access Point corporativo Cisco/Aruba na UNIP) emite múltiplos BSSIDs virtuais da mesma coordenada $(x_i, y_i)$:
* O ângulo entre as antenas virtuais é nulo ($\Delta\theta = 0^\circ \implies \sin 0^\circ = 0$), tornando os vetores colineares e as linhas da matriz dependentes;
* A diferença de atenuação de parede entre `2.4 GHz` e `5 GHz` cria **circunferências concêntricas de raios diferentes**, distorcendo o cálculo da Google Geolocation API.

### 2.2. Deduplicação Binária e Trava de Capacidade (`>= 64` — Linhas 76–115)
Antes mesmo de invocar a Min-Heap, o laço de deduplicação impõe um teto estrito de **64 roteadores físicos únicos** (`if len(redes_filtradas) >= 64: break`), espelhando os buffers `macs_salvos[64][6]` e `rssi_salvos[64]` da Stack do ESP32.

Para garantir que cada um dos BSSIDs salvos represente um **roteador fisicamente distinto**, o simulador converte os 6 octetos hexadecimais de cada MAC em inteiros (`m1 = [int(x, 16) for x in mac_norm.split(':')]`) e aplica a disjunção booleana $\text{Clone}(m_1, m_2) \iff R_{\text{res}} \lor R_{\text{ent}}$:

```python
for r in redes:
    if len(redes_filtradas) >= 64:
        break # Trava de complexidade idêntica ao C++: barra explosão O(N^2) em ambientes com 200+ redes
    ...
    # Regra A: ISP/Residencial Comum (5 primeiros octetos idênticos -> slice [:14] da string "AA:BB:CC:DD:EE")
    regra_residencial = (existente["macAddress"][:14] == mac_norm[:14])

    # Regra B: Enterprise APs (Cisco/Aruba)
    # Máscara 0xFD (11111101) ignora o bit U/L (0x02) no 1º octeto + igualdade nos octetos 1, 2, 4 e 5
    regra_enterprise = (
        (m1[0] & 0xFD) == (m2[0] & 0xFD) and
        m1[1] == m2[1] and m1[2] == m2[2] and
        m1[4] == m2[4] and m1[5] == m2[5]
    )

    if regra_residencial or regra_enterprise:
        is_clone_virtual = True
        # Funde o clone mantendo apenas a leitura física de maior potência (sem Filtro de Kalman)
        if rssi > existente["signalStrength"]:
            existente["macAddress"] = r["macAddress"]
            existente["signalStrength"] = rssi
        break
```

---

## 🌲 3. Seleção Top-10 via Min-Heap $O(N_{\text{únicos}} \log K)$ (`heapq.nlargest`)

Graças à trava `len(redes_filtradas) >= 64` da Seção 2, mesmo que o `pywifi` capture $200$ redes brutas no ar, a Min-Heap da Seção 3 **jamais processa 200 elementos** — ela recebe um universo estritamente truncado de $N_{\text{únicos}} \le 64$ roteadores físicos (Linha 122):

```python
import heapq
top_10 = heapq.nlargest(10, redes_filtradas, key=lambda x: x["signalStrength"])
```

Internamente, a implementação em C do `heapq.nlargest(K, iterable)` instancia uma **Min-Heap de tamanho fixo $K = 10$**, faz o *build-heap* inicial nos 10 primeiros elementos e percorre no máximo os **$54$ elementos restantes** (`64 - 10`), substituindo a raiz apenas quando encontra um `signalStrength` superior ($\le 54 \times 3 = 162$ operações no pior caso), reproduzindo com fidelidade o fluxo bare-metal do ESP32.

---

## 🔐 4. Blindagem Criptográfica `AES-256-GCM` (`encrypt_aes_gcm`)

Para replicar o envelope AEAD gerado pelo `mbedtls_gcm_crypt_and_tag` do C++, a função [`encrypt_aes_gcm()`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py#L22-L36) utiliza a primitiva `AESGCM` da biblioteca `cryptography`:

```python
def encrypt_aes_gcm(payload: str, secret_key: str):
    aes_key = hashlib.sha256(secret_key.encode('utf-8')).digest() # 32 bytes (256 bits)
    aesgcm = AESGCM(aes_key)
    iv = os.urandom(12)                                           # 12 bytes CSPRNG do SO
    ciphertext_and_tag = aesgcm.encrypt(iv, payload.encode('utf-8'), None)
    
    # Separa o Ciphertext dos últimos 16 bytes (Auth Tag de 128 bits no Corpo de Galois)
    ciphertext = ciphertext_and_tag[:-16]
    tag = ciphertext_and_tag[-16:]
    ...
```

> **Detalhe de Interoperabilidade C++ $\leftrightarrow$ Python**: Enquanto o `mbedtls` no C++ preenche `ciphertext` e `tag` em buffers separados e a biblioteca `cryptography` do Python retorna `ciphertext + tag` concatenados, o simulador fatia os últimos 16 bytes (`[-16:]`) para emitir o JSON idêntico ao do ESP32 (`{"station_id", "iv", "tag", "ciphertext"}`), que é posteriormente reagrupado por `decrypt_location_payload()` na API.
