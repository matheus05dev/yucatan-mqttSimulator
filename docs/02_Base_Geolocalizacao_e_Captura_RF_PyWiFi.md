# 02 — Base da Geolocalização no Simulador: Captura RF Multiplataforma, Filtro GDOP & `AES-256-GCM`

Este documento detalha como o [`simulator.py`](file:///C:/Users/Usuario/Documents/Projetos/yucatan-mqttSimulator/simulator.py) atua como um Gêmeo Digital fiel da camada de radiolocalização do ESP32, suportando nativamente **Windows, Linux e macOS (Apple Silicon / Intel)**, aplicando o filtro espacial contra diluição geométrica de precisão (**GDOP**) e cifrando o envelope em **`AES-256-GCM`**.

---

## 📡 1. Suporte Multiplataforma Nativo de Radiolocalização

Para garantir paridade em qualquer ambiente de desenvolvimento (estações de trabalho Windows, servidores Linux e MacBooks Apple Silicon), o simulador implementa 3 drivers de captura de RF com detecção automática (`sys.platform`):

### A. Driver Windows / Linux (`scan_windows_linux_wifi`)
* **Windows / Linux com `pywifi`**: Acessa a API WLAN nativa do Kernel (`wlanapi.dll` no Windows / `wpasupplicant` no Linux). Força a varredura ativa de canais (`iface.scan()`) com janela de estabilização de $4\text{s}$, capturando BSSIDs e potência bruta em decibéis-miliwatt (`dBm`).
* **Linux Fallback (NetworkManager CLI)**: Se o `pywifi` não estiver compilado, utiliza `nmcli -t -f BSSID,SIGNAL dev wifi`, convertendo a qualidade percentual de sinal para escala logarítmica $\text{dBm} \approx \frac{\text{Signal}}{2} - 100$.
* **Windows Fallback (`netsh`)**: Caso a interface `pywifi` esteja em uso exclusivo por outro processo, invoca `netsh wlan show networks mode=bssid`.

### B. Driver Apple macOS Nativo (`scan_macos_wifi`)
* **Apple80211 Framework (`airport -s`)**: Acessa o binário interno da Apple localizado em `/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport -s`. Extrai com regex os BSSIDs de hardware e RSSI direto da placa AirPort/Broadcom/Apple Wi-Fi.
* **Fallback de Perfil (`system_profiler SPAirPortDataType`)**: Se o macOS (ex: Sonoma/Sequoia) bloquear o scanning passivo por falta de permissão de Localização concedida ao Terminal nos Ajustes do Sistema, o driver captura automaticamente o BSSID e RSSI da rede ativa conectada.
* **Fallback `.env` (`SIMULATOR_WIFI_BSSIDS`)**: Permite injetar lista estática de MACs reais no `.env`.

### C. Driver Preset Georreferenciado Calibrado (`PRESET_BSSIDS_UNIP_SOROCABA`)
* Para desenvolvimento em **Máquinas Virtuais, WSL, Docker ou MacBooks sem acesso de rádio**, o simulador fornece 10 BSSIDs reais calibrados da região do campus **UNIP Éden - Sorocaba**.
* Permite que a **Google Geolocation API** no backend da Yucatan API resolva as coordenadas geográficas e execute a ofuscação LGPD mesmo sem hardware de rádio físico conectado.

---

## 📐 2. Base da Geolocalização & Filtro Espacial Contra Colapso de GDOP

Assim como no firmware C++ (`estacao.cpp`), o simulador prepara o vetor de BSSIDs para que o estimador de **Trilateração (OLS / WLS)** não sofra colapso geométrico.

### 2.1. O Problema das Redes Gêmeas na Matriz de Trilateração & Modelagem Vetorial
A topologia de RF que cerca a placa Wi-Fi é modelada como um **Dígrafo em Estrela Convergente** $G=(V, E)$, onde os vetores incidentes $\vec{v}_i = \vec{r}_0 - \vec{r}_i$ formam um **feixe concorrente com mesmo sentido** (apontam para o computador/ESP32). Para haver solução determinada em trilateração, as direções azimutais $\theta_i$ **jamais podem ser paralelas/colineares** ($\Delta\theta > 0$).

Pela equação de perda de caminho ($d_i = 10^{\frac{\text{TxPower}-\text{RSSI}_i}{10n}}$) e pela matriz de visada angular $H$, o erro horizontal da posição estimada é multiplicado pelo **HDOP ($\sqrt{\text{Tr}((H^T H)^{-1})}$)**.
Quando um mesmo roteador físico (residencial Dual-Band ou Access Point corporativo Cisco/Aruba na UNIP) emite múltiplos BSSIDs virtuais da mesma coordenada $(x_i, y_i)$:
* O ângulo entre as antenas virtuais é nulo ($\Delta\theta = 0^\circ \implies \sin 0^\circ = 0$), tornando os vetores colineares e as linhas da matriz dependentes;
* A diferença de atenuação de parede entre `2.4 GHz` e `5 GHz` cria **circunferências concêntricas de raios diferentes**, distorcendo o cálculo da Google Geolocation API.

### 2.2. Deduplicação Binária e Trava de Capacidade (`>= 64`)
Antes mesmo de invocar a Min-Heap, o laço de deduplicação impõe um teto estrito de **64 roteadores físicos únicos** (`if len(redes_filtradas) >= 64: break`), espelhando os buffers `macs_salvos[64][6]` e `rssi_salvos[64]` da Stack do ESP32.

Para garantir que cada um dos BSSIDs salvos represente um **roteador fisicamente distinto**, o simulador converte os 6 octetos hexadecimais de cada MAC em inteiros (`m1 = [int(x, 16) for x in mac_norm.split(':')]`) e aplica a disjunção booleana $\text{Clone}(m_1, m_2) \iff R_{\text{res}} \lor R_{\text{ent}}$:

```python
for r in redes:
    if len(redes_filtradas) >= 64:
        break # Trava de complexidade idêntica ao C++
    ...
    # Regra A: ISP/Residencial Comum (5 primeiros octetos idênticos -> slice [:14])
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
        # Funde o clone mantendo apenas a leitura física de maior potência
        if rssi > existente["signalStrength"]:
            existente["macAddress"] = r["macAddress"]
            existente["signalStrength"] = rssi
        break
```

---

## 🌲 3. Seleção Top-10 via Min-Heap $O(N_{\text{únicos}} \log K)$ (`heapq.nlargest`)

Graças à trava `len(redes_filtradas) >= 64`, mesmo que o rádio capture $200$ redes brutas no ar, a Min-Heap **jamais processa 200 elementos** — ela recebe um universo estritamente truncado de $N_{\text{únicos}} \le 64$ roteadores físicos:

```python
import heapq
top_10 = heapq.nlargest(10, redes_filtradas, key=lambda x: x["signalStrength"])
```

Internamente, a implementação em C do `heapq.nlargest(K, iterable)` instancia uma **Min-Heap de tamanho fixo $K = 10$**, faz o *build-heap* inicial nos 10 primeiros elementos e percorre no máximo os **$54$ elementos restantes** (`64 - 10`), substituindo a raiz apenas quando encontra um `signalStrength` superior ($\le 54 \times 3 = 162$ operações no pior caso), reproduzindo com fidelidade o fluxo bare-metal do ESP32.

---

## 🔐 4. Blindagem Criptográfica `AES-256-GCM` (`encrypt_aes_gcm`)

Para replicar o envelope AEAD gerado pelo `mbedtls_gcm_crypt_and_tag` do C++, a função `encrypt_aes_gcm()` utiliza a primitiva `AESGCM` da biblioteca `cryptography`:

```python
def encrypt_aes_gcm(payload: str, secret_key: str):
    aes_key = hashlib.sha256(secret_key.encode('utf-8')).digest() # 32 bytes (256 bits)
    aesgcm = AESGCM(aes_key)
    iv = os.urandom(12)                                           # 12 bytes CSPRNG do SO
    ciphertext_and_tag = aesgcm.encrypt(iv, payload.encode('utf-8'), None)
    
    # Separa o Ciphertext dos últimos 16 bytes (Auth Tag de 128 bits no Corpo de Galois)
    ciphertext = ciphertext_and_tag[:-16]
    tag = ciphertext_and_tag[-16:]
```

O envelope cifrado gerado é publicado no tópico MQTT:
`estacao/{station_id}/localizacao`
com `{"station_id", "iv", "tag", "ciphertext"}`, que a **Yucatan API** decifra e encaminha à **Google Geolocation API**.
