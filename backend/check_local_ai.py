import time
from pathlib import Path

import openvino_genai as ov_genai


def main():
    model_path = Path(
        input("Enter local model folder path: ").strip().strip('"')
    )

    if not model_path.is_dir():
        print("ERROR: Model folder does not exist.")
        return

    device = input("Enter device (CPU/GPU): ").strip().upper()

    if device not in ("CPU", "GPU"):
        print("Invalid device.")
        return

    print(f"Loading model on {device}...")

    start = time.perf_counter()

    pipe = ov_genai.VLMPipeline(
        str(model_path),
        device
    )

    print(f"Model loaded in {time.perf_counter() - start:.2f} seconds")

    prompt = """
    Act as a data scientist.

    A dataset contains 100 rows, 8 columns,
    12 missing values and 5 duplicate records.

    Suggest three data cleaning recommendations.
    /no_think
    """

    config = ov_genai.GenerationConfig()
    config.max_new_tokens = 256
    config.do_sample = False

    print("\nGenerating analysis...\n")

    start = time.perf_counter()

    result = pipe.generate(
        prompt,
        images=[],
        generation_config=config
    )

    print(result)

    print(
        f"\nInference time: "
        f"{time.perf_counter() - start:.2f} seconds"
    )


if __name__ == "__main__":
    main()