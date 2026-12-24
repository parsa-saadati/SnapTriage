"""Remove raw inputs and extracted text for completed tickets older than the chosen period."""

import argparse
from . import db


def purge(days):
    if days <= 0:
        raise ValueError("Retention must be positive")
    with db.connection() as cur:
        cur.execute(
            """UPDATE tickets SET description='[حذف شده]',log_text='', image_data=NULL,image_mime=NULL,
            observations='{}', outcome=(outcome - 'root_cause_hypothesis' - 'customer_reply_draft' - 'next_action'
            - 'question') || '{"evidence":[]}'::jsonb, raw_purged_at=now()
            WHERE raw_purged_at IS NULL AND status IN ('Ready','Needs Human Review')
            AND updated_at<now()-%s*interval '1 day'""",
            (days,),
        )
        return cur.rowcount


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, required=True)
    print(purge(parser.parse_args().days))
