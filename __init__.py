"""Subsample View plugin for FiftyOne.

Operator:
  ``subsample_and_save_view`` — randomly subsamples a dataset (or the current
  view) down to ``sample_size`` samples and saves the result as a persistent
  named view. This lets you generate/visualize embeddings on a tractable subset
  of a very large (1-2M+) dataset, since the Embeddings panel doesn't render
  that many points smoothly.

  Runs as a delegated operation so it scales to large datasets. The random
  sample is materialized once (in the delegated op) and saved as a
  ``select(ids)`` view (indexed ``_id`` lookup), not a seeded ``take`` (which
  re-runs an unindexed COLLSCAN + sort over the full collection on every view
  load — minutes on a multi-million-sample dataset). This keeps the saved view
  fast to open in the App.
"""

import fiftyone.operators as foo
import fiftyone.operators.types as types


class SubsampleAndSaveView(foo.Operator):
    @property
    def config(self):
        return foo.OperatorConfig(
            name="subsample_and_save_view",
            label="Subsample and save view",
            description=(
                "Randomly subsample the dataset (or current view) to a smaller "
                "named view, for embeddings on very large datasets"
            ),
            allow_immediate_execution=True,
            allow_delegated_execution=True,
            default_choice_to_delegated=True,
        )

    def resolve_input(self, ctx):
        inputs = types.Object()
        inputs.int(
            "sample_size",
            label="Sample size",
            description="Number of samples to keep in the subset",
            default=100000,
            required=True,
        )
        inputs.str(
            "view_name",
            label="Saved view name",
            description="Name for the new saved view (shows in the App's view dropdown)",
            required=True,
        )
        inputs.int(
            "seed",
            label="Random seed",
            description="Seed for reproducible sampling",
            default=51,
        )
        inputs.bool(
            "from_current_view",
            label="Sample from the current view",
            description="Sample from the current (filtered) view instead of the entire dataset",
            default=False,
        )
        inputs.bool(
            "overwrite",
            label="Overwrite if the view name already exists",
            default=False,
        )
        return types.Property(inputs, view=types.View(label="Subsample and save view"))

    def resolve_delegation(self, ctx):
        # Force a delegated operation for large sources; otherwise let the user
        # choose (the form defaults to delegated via default_choice_to_delegated).
        try:
            return len(self._source(ctx)) > 100_000 or None
        except Exception:
            return None

    def execute(self, ctx):
        params = ctx.params
        view_name = params["view_name"]
        sample_size = int(params["sample_size"])
        seed = params.get("seed")
        overwrite = bool(params.get("overwrite", False))

        src = self._source(ctx)
        total = len(src)
        n = min(sample_size, total)

        ctx.log(
            f"Subsampling {n} of {total} samples (seed={seed}) into saved view "
            f"'{view_name}'"
        )

        # Materialize the random sample ONCE here (in the delegated op), then
        # save the view as an indexed _id lookup rather than a `take`.
        #
        # A seeded `take()` compiles to {$addFields: _rand_take}, {$sort}, {$limit}
        # over the FULL collection — an unindexed COLLSCAN + sort of every doc on
        # *each* view load (minutes on a multi-million-sample dataset). `select(ids)`
        # compiles to {$match: {_id: {$in: ids}}}, which uses the always-present _id
        # index, so loading the saved view is an indexed lookup of just the subset.
        #
        # Note: the IDs are stored in the saved-view document; 100K IDs is ~a few MB,
        # well under MongoDB's 16MB BSON limit (revisit for subsets in the millions).
        sample_ids = src.take(n, seed=seed).values("id")
        view = src.select(sample_ids)
        ctx.dataset.save_view(
            view_name,
            view,
            description=f"Random {n}-sample subset (seed={seed})",
            overwrite=overwrite,
        )

        # Refresh the App so the new saved view shows up without a manual reload.
        # (Takes effect for immediate execution, where there's a live App
        # session; a delegated run has no live client to refresh.)
        ctx.ops.reload_dataset()

        return {
            "view_name": view_name,
            "sample_count": n,
            "source_total": total,
        }

    def resolve_output(self, ctx):
        outputs = types.Object()
        outputs.str("view_name", label="Saved view")
        outputs.int("sample_count", label="Samples in view")
        outputs.int("source_total", label="Source size")
        return types.Property(outputs, view=types.View(label="Subsample complete"))

    @staticmethod
    def _source(ctx):
        """The collection to sample from: current view (if requested) or dataset."""
        if ctx.params.get("from_current_view") and ctx.view is not None:
            return ctx.view
        return ctx.dataset


def register(p):
    p.register(SubsampleAndSaveView)
