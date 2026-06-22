# Subsample View Plugin for FiftyOne

A [FiftyOne](https://github.com/voxel51/fiftyone) plugin that randomly subsamples a dataset into a smaller, persistent **saved view** — so you can generate and explore embeddings on a tractable subset of a very large (1–2M+) dataset.

The Embeddings panel doesn't render millions of points smoothly. This plugin lets you carve out a random ~100K subset as a named view, then run `compute_visualization` on that view to explore embeddings, while keeping similarity search available over the full dataset.

The random sample is materialized **once** (in a delegated operation) and saved as a `select(ids)` view — an indexed `_id` lookup — rather than a seeded `take` view. This makes the saved view fast to open even on multi-million-sample datasets (see [How It Works](#how-it-works)).

## Installation

```shell
fiftyone plugins download https://github.com/mgustineli/subsample-view
```

## Operators

### Subsample and save view

Randomly subsamples the dataset (or current view) and saves the result as a named view.

- **Sample size** — number of samples to keep in the subset (default: `100000`)
- **Saved view name** — name for the new saved view (shows in the App's view dropdown)
- **Random seed** — seed for reproducible sampling (default: `51`)
- **Sample from the current view** — sample from the current (filtered) view instead of the entire dataset
- **Overwrite if the view name already exists** — replace an existing saved view of the same name

Supports delegated execution (schedule on builtin) and defaults to delegated, so it scales to very large datasets. The operator automatically forces delegated execution when the source has more than 100K samples.

## Usage

1. Open the FiftyOne App and load a dataset
2. Open the operator search and look for **"Subsample and save view"**
3. Set the sample size and a view name, then click **Schedule** (or **Execute** for small datasets)
4. Once complete, select the new view from the view dropdown — it opens quickly because it's an indexed `select` view
5. Run `compute_visualization` on the subset view to explore embeddings in the Embeddings panel

## How It Works

Typing `Take 100000` in the view bar (or saving a `take` view in code) backs the view with FiftyOne's seeded `Take` stage, which compiles to:

```python
{"$addFields": {"_rand_take": {"$mod": [randint, "$_rand"]}}}
{"$sort": {"_rand_take": 1}}
{"$limit": size}
```

That `$addFields` + `$sort` runs over the **entire** collection with no index — an unindexed COLLSCAN + in-memory sort that re-executes **every time the view loads**. On a 1.9M-sample dataset that's several minutes per load.

This plugin instead resolves the random sample once, in the delegated operation, and saves the subset as a `Select` view:

```python
sample_ids = src.take(n, seed=seed).values("id")
view = src.select(sample_ids)
dataset.save_view(view_name, view)
```

`Select(ids)` compiles to `{"$match": {"_id": {"$in": ids}}}`, which uses the always-present `_id` index. The expensive scan happens once in the background worker; opening the saved view afterward is an indexed lookup of just the subset, so it loads in seconds.

The sampled IDs are stored in the saved-view document. 100K IDs is a few MB — well under MongoDB's 16MB document limit. For subsets in the millions, watch that limit.
