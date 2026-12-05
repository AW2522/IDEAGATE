"""Writes finetune/train.ipynb (the Kaggle training notebook) from the cells below.

Kept as a script so the notebook is reviewable as plain Python in pull requests;
run `python finetune/make_notebook.py` after editing a cell.
"""

import json
from pathlib import Path

CELLS: list[tuple[str, str]] = [
    (
        "md",
        """# IdeaGate M10t: fine-tune a 1.5B scoring model with QLoRA

**Goal (Project Guide 6):** not a smarter model than the hosted one, but a *cheaper, faster and more
consistent* one that follows our rubric format and the evidence rule (always cite real ids).

**Plan of this notebook**
1. Install Unsloth (fast LoRA training on one free T4 GPU).
2. Load `Qwen2.5-1.5B-Instruct` in 4-bit (QLoRA): the frozen base takes ~1.2 GB of GPU memory.
3. Add LoRA adapters: small trainable matrices (~1% of the weights) beside the frozen ones.
4. Train on `train.jsonl`, watch the loss on `val.jsonl` every epoch (stop if it rises: overfitting).
5. Merge the adapter into the base and export **GGUF q4_k_m** (~1 GB) so it runs on a laptop CPU.
6. Save the settings to `train_settings.json` (the guide asks for them in the repository).

**Kaggle settings:** Accelerator = GPU T4, Internet = on. Add the dataset `ideagate-scoring`
(the three JSONL files from `finetune/data/`) with *Add Input*.""",
    ),
    (
        "code",
        """%%capture
!pip install -q unsloth
# Unsloth pins compatible versions of torch, transformers, trl, peft and bitsandbytes.""",
    ),
    (
        "md",
        """## 1. Settings
Every number here is recorded in `train_settings.json` at the end.
- **rank 16**: size of the LoRA matrices. Higher = more capacity, more risk of overfitting a small dataset.
- **alpha 16**: scales the adapter's effect (alpha / rank = 1 is a safe default).
- **learning rate 2e-4**: standard for LoRA; full fine-tuning would use ~100x less.
- **3 epochs**: ~290 examples are few; 2-3 passes are enough, more memorises them.
- **batch 2 x accumulation 4 = 8 examples per update**: fits the T4's 15 GB.""",
    ),
    (
        "code",
        """import glob
import json
import os
SETTINGS = {
    "base_model": "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit",
    "method": "QLoRA (4-bit base, LoRA adapters)",
    "max_seq_length": 2048,  # prompts measured at ~1,150 tokens + ~150 for the answer
    "lora_rank": 16, "lora_alpha": 16, "lora_dropout": 0.0,
    "target_modules": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    "learning_rate": 2e-4, "epochs": 3,
    "per_device_batch_size": 2, "gradient_accumulation_steps": 4,
    "warmup_ratio": 0.05, "lr_scheduler": "cosine", "weight_decay": 0.01,
    "seed": 13, "loss_on": "assistant reply only",
    "export": "gguf q4_k_m",
}
DATA = os.path.dirname(glob.glob("/kaggle/input/**/train.jsonl", recursive=True)[0])
print("data folder:", DATA)""",
    ),
    (
        "md",
        """## 2. Load the base model in 4-bit
QLoRA = the frozen base weights are stored in 4 bits (NF4), the small LoRA adapters train in 16 bits.
That is why a 1.5B model trains on a free GPU.""",
    ),
    (
        "code",
        """from unsloth import FastLanguageModel
model, tokenizer = FastLanguageModel.from_pretrained(
    SETTINGS["base_model"], max_seq_length=SETTINGS["max_seq_length"], load_in_4bit=True)
model = FastLanguageModel.get_peft_model(
    model, r=SETTINGS["lora_rank"], lora_alpha=SETTINGS["lora_alpha"],
    lora_dropout=SETTINGS["lora_dropout"], target_modules=SETTINGS["target_modules"],
    bias="none", use_gradient_checkpointing="unsloth", random_state=SETTINGS["seed"])
model.print_trainable_parameters()  # ~1% of the weights train""",
    ),
    (
        "md",
        """## 3. Data in the chat format
Each line is `{"messages": [system, user, assistant]}`: the system prompt holds the rubric, the user
message the idea, student, features and evidence (built by M9's own `build_prompt`), the assistant
reply the checked JSON score. The chat template turns it into the exact text Qwen was trained on.""",
    ),
    (
        "code",
        """from datasets import load_dataset
data = load_dataset("json", data_files={
    "train": f"{DATA}/train.jsonl", "val": f"{DATA}/val.jsonl"})
def to_text(batch):
    return {"text": [tokenizer.apply_chat_template(m, tokenize=False) for m in batch["messages"]]}
data = data.map(to_text, batched=True)
print(data)
print(data["train"][0]["text"][-400:])  # the end: the assistant's JSON answer""",
    ),
    (
        "md",
        """## 4. Train
`train_on_responses_only` masks the prompt: the loss counts only the assistant's JSON.
The model learns *how to answer*, not to repeat the (long) evidence it is given.""",
    ),
    (
        "code",
        """from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only
config = SFTConfig(
    dataset_text_field="text",
    per_device_train_batch_size=SETTINGS["per_device_batch_size"],
    gradient_accumulation_steps=SETTINGS["gradient_accumulation_steps"],
    num_train_epochs=SETTINGS["epochs"], learning_rate=SETTINGS["learning_rate"],
    warmup_ratio=SETTINGS["warmup_ratio"], lr_scheduler_type=SETTINGS["lr_scheduler"],
    weight_decay=SETTINGS["weight_decay"], seed=SETTINGS["seed"],
    # Evaluate and save every epoch; at the end keep the epoch with the lowest val loss,
    # so a last epoch that starts to overfit is not the one we export.
    eval_strategy="epoch", save_strategy="epoch", save_total_limit=2,
    load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
    logging_steps=5, optim="adamw_8bit", report_to="none", output_dir="out")
common = {"model": model, "train_dataset": data["train"], "eval_dataset": data["val"], "args": config}
try:  # newer TRL calls the tokenizer `processing_class`
    trainer = SFTTrainer(processing_class=tokenizer, **common)
except TypeError:
    trainer = SFTTrainer(tokenizer=tokenizer, **common)
trainer = train_on_responses_only(trainer,
    instruction_part="<|im_start|>user\\n", response_part="<|im_start|>assistant\\n")
stats = trainer.train()
history = [h for h in trainer.state.log_history if "eval_loss" in h or "loss" in h]
for h in history:
    print(h)""",
    ),
    (
        "md",
        """## 5. Quick check on one validation example
The answer must be valid JSON in our schema and cite only ids from the prompt.""",
    ),
    (
        "code",
        """FastLanguageModel.for_inference(model)
ex = data["val"][0]["messages"]
prompt = tokenizer.apply_chat_template(ex[:2], tokenize=False, add_generation_prompt=True)
ids = tokenizer(prompt, return_tensors="pt").to("cuda")
out = model.generate(**ids, max_new_tokens=300, temperature=0.0, do_sample=False)
reply = tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
print("model :", reply)
print("label :", ex[2]["content"])
json.loads(reply)  # fails loudly if not JSON""",
    ),
    (
        "md",
        """## 6. Merge and export GGUF
Merging adds the adapter into the base weights (one model, no PEFT needed to run it).
q4_k_m keeps ~4.5 bits per weight: ~1 GB, runs on CPU with llama.cpp at a small quality cost.""",
    ),
    (
        "code",
        """model.save_pretrained_gguf("ideagate-scorer", tokenizer, quantization_method="q4_k_m")
gguf = glob.glob("ideagate-scorer*/*.gguf") + glob.glob("*.gguf")
print(gguf)
SETTINGS["train_loss_history"] = history
SETTINGS["train_runtime_s"] = stats.metrics.get("train_runtime")
SETTINGS["best_checkpoint"] = trainer.state.best_model_checkpoint
SETTINGS["best_eval_loss"] = trainer.state.best_metric
import importlib.metadata as md
SETTINGS["versions"] = {p: md.version(p) for p in
    ("unsloth", "trl", "transformers", "peft", "torch", "bitsandbytes", "datasets")}
with open("train_settings.json", "w") as f:
    json.dump(SETTINGS, f, indent=2)
# Download the .gguf and train_settings.json from the Output panel (right side).""",
    ),
]


def main() -> None:
    cells = []
    for kind, text in CELLS:
        lines = text.split("\n")
        source = [line + "\n" for line in lines[:-1]] + [lines[-1]]
        cell = {
            "cell_type": "markdown" if kind == "md" else "code",
            "metadata": {},
            "source": source,
        }
        if kind == "code":
            cell |= {"execution_count": None, "outputs": []}
        cells.append(cell)
    nb = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "accelerator": "GPU",
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    out = Path(__file__).with_name("train.ipynb")
    out.write_text(json.dumps(nb, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
