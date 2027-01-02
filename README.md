# Spark Switch

[![CI](https://github.com/sparkoslab/spark-switch/actions/workflows/ci.yml/badge.svg)](https://github.com/sparkoslab/spark-switch/actions/workflows/ci.yml) [![License: free for personal use](https://img.shields.io/badge/license-PolyForm_Noncommercial_1.0.0-blue)](LICENSE) [![Commercial use: paid license](https://img.shields.io/badge/commercial_use-paid_license-orange)](COMMERCIAL_LICENSE.md)

Run your own AI models and swap them whenever you like, without touching your apps. They keep one address and one model name. Spark Switch sends each question to the model that is loaded, on whichever of your machines it runs.

![The demo: two made-up machines and four models](docs/demo.jpg)

## Try it in ten seconds

You need Python 3.9 or newer, and git. On Windows, type `py` where it says `python3`. Nothing to install.

```bash
git clone https://github.com/sparkoslab/spark-switch
cd spark-switch
python3 -m spark_switch --demo
```

Open <http://localhost:8343>. Press **Coding**, and ask something while it loads: your question waits and the new model answers it. The machines, meters and answers are made up. No model runs, and the demo doesn't read your settings or contact anybody.

If the port is taken you get one line that says so. Add `--port 18343`.

> **Tested on Windows and Linux by GitHub's machines** on January 2, 2027, with Python 3.9 and 3.15 ([the run](https://github.com/sparkoslab/spark-switch/actions/runs/53333270289)): the commands above word for word, the page, Ctrl-C and the app's own tests, except those that need a browser, an extra package or another system. It happens again after every change. On macOS so far only on our own Mac, with Python 3.9 and 3.14.
>
> **Tried:** the demo, on a Mac (Python 3.9) and in a bare Linux container (Python 3.14), clicked through in Chromium and in WebKit, the engine Safari uses. And [real switching with Ollama and llama.cpp](#how-far-it-is-tested). **Not proven yet:** vLLM, LM Studio, a real phone, a person at a real Windows computer.

## Use it for real

```bash
python3 -m spark_switch
```

**Setup** opens by itself and looks for Ollama, vLLM, llama.cpp and LM Studio on this computer. Add the address of an engine on another machine, name the models you want to switch between, and press **Save**. Then point your apps at it, once:

| In your app | Value |
|---|---|
| Base URL | `http://localhost:8343/v1` |
| Model | `spark` |
| API key | Anything, on this computer |

```bash
curl http://localhost:8343/v1/chat/completions -d '{"model":"spark","messages":[{"role":"user","content":"Hello"}]}'
```

| The app asks for | It gets |
|---|---|
| `spark`, or a name nobody knows, like `gpt-4` | The active model |
| One of your profile names, like `Coding` | That profile's model, without switching to it |
| A model one of your machines has | That model there |

Apps may use `/v1/chat/completions`, the newer `/v1/responses` or the older `/v1/completions`, as far as your engine knows them. Answers come through word by word. When an app hangs up, the model is told to stop. The headers `X-Spark-Model` and `X-Spark-Machine` say who answered.

![On a phone-sized screen](docs/phone.jpg)

## What happens when you switch

1. If the new model needs a machine another one is on, that one **finishes the answers it is writing** and leaves. **Don't wait** cuts them off.
2. The new one loads. Questions that arrive meanwhile wait for it.
3. If it fails, **the old one comes back** and the page says why.

If the two are on different machines, the old one keeps answering until the new one is ready, and stays loaded.

| Engine | What Spark Switch does |
|---|---|
| Ollama | Loads and unloads models itself |
| Any other, with a `start` command in the settings | Starts and stops the program |
| Any other, without one | Only sends questions there. You start it yourself |

**Making room is thorough.** On a machine the new model needs, every model Ollama has loaded there may be unloaded, also one you loaded by hand.

### Commands, and models across two machines

Those go in `~/.spark-os/switch.yaml`; [the example](switch.example.yaml) shows each one. The page can't add or change a command, so nobody who reaches the page can make it run something new. `also: [Closet]` says a model needs a second machine too. The engine does the splitting; Spark Switch clears both machines and shows where it runs.

### Meters of another machine

This computer's meters work at once: NVIDIA cards through `nvidia-smi`, Apple chips through what macOS reports. For another machine, copy this folder there and run:

```bash
python3 -m spark_switch --meters
```

It prints two lines to add to the settings. It tells how busy that machine is and nothing else, and only with its key. What a machine doesn't report is left out.

### Your other devices

```bash
python3 -m spark_switch --lan
```

This prints an address with a key, for apps and for the page. Other devices can switch models but can't change settings. The connection isn't encrypted, so use it on a network you trust. For an app in a container, add `--host-name host.docker.internal`.

## Privacy

- It talks to the addresses in your settings and nobody else. **An address on the internet is refused**, also when a name at home suddenly points there.
- Questions and answers pass through and aren't stored or logged. Your engines may keep their own logs.
- Keys and settings are in `~/.spark-os`, readable only by your user account. The page never shows an engine's key.
- Other websites can't use it through your browser.

## How far it is tested

| | State |
|---|---|
| Switching, waiting, stopping, going back, streaming, settings, keys, page | 72 automatic tests against pretend engines and recorded answers of real ones, with a real browser engine (Chromium) at phone and desktop size |
| "The demo touches nothing" | A test writes down every program, file and outside address it uses. There are none |
| macOS and Linux | The tests pass on both. On Linux without the browser part |
| A real model on another machine | Two short questions to a 30B model, one of them streamed, came back right |
| Meters | Read on a Mac with an Apple chip and on a Linux machine with an NVIDIA chip |
| **Real switching with Ollama** 0.40.26 | Tried on January 2, 2027, on a processor, with llama3.2:1b and qwen3:0.6b: answers being written were finished first, questions that waited were all answered by the new model, Stop while loading, Ollama off and on again |
| **Real switching with llama.cpp** (llama-server, build 10358) | Tried the same day: Spark Switch started and ended two of them by command, went back to the old one when a command failed, and changed between them and Ollama |
| OpenAI's own Python program, 3.77 | Chat, streaming, tools, its newer and older addresses, the list of models. A picture for a model that can't see gets Ollama's own clear error |
| vLLM, LM Studio | **Not tried yet.** It follows their documented addresses |
| Windows and Linux | The demo and the tests, except those that need a browser, an extra package or another system, on GitHub's machines. **Not yet by a person at a real Windows computer** |
| AMD and Intel graphics, Safari, Firefox | **Not tried.** There is no meter for AMD or Intel cards |

Good to know:

- Only text answers and the list of models. No embeddings, no making of pictures, no speech. A picture in a question goes through, if your model can see.
- Ollama quietly drops the oldest part of a question that is longer than the model holds, and without a big graphics card that is 4,096 tokens. Start it with a higher `OLLAMA_CONTEXT_LENGTH` for long texts.
- An engine with several models often doesn't say which one is in memory. The page then says so.
- Two copies of Spark Switch don't know about each other.

```bash
python3 -m unittest                     # the browser tests need playwright with its Chromium, or they are skipped
python3 scripts/privacy_gate.py         # looks for personal things in every file and every commit
```

## How it works

```
your apps ──▶ /v1 ──▶ proxy.py ──▶ safe.py (home network only) ──▶ the engine with the active model
                          │
the page ───▶ /api ──▶ cluster.py: which model is active, load, unload, start, stop
                          └──▶ stats.py: GPU and memory
```

It is plain Python and plain JavaScript, with no build step and no packages.

## Part of Spark OS

It works alone, and with the other [Spark OS Lab](https://github.com/sparkoslab/spark-os) apps: `spark-os install switch`.

Found it useful? A star helps other people find it. Something broken? [Open an issue](https://github.com/sparkoslab/spark-switch/issues).

**Running multi-model local AI servers?** See the [Dual-DGX Spark Local AI Field Guide](https://sparkoslab.github.io/kits/#field-guide) and the [Local AI Agent Benchmark & Multi-GPU Ops Kit](https://sparkoslab.github.io/kits/#agent-eval).

## License

**Free for personal use**: your home, your home lab, learning and hobby projects, under the [PolyForm Noncommercial License 1.0.0](LICENSE). **If you use it to make money, you need a paid license**: [what counts, and how to get one](COMMERCIAL_LICENSE.md) ([sparkoslab.github.io/licensing](https://sparkoslab.github.io/licensing/)).

Everything up to commit [`9a63a94`](https://github.com/sparkoslab/spark-switch/tree/9a63a94) came out under MIT, and those copies stay MIT.

Spark Switch isn't made by or connected with Ollama, vLLM, llama.cpp, LM Studio, NVIDIA or Apple.
