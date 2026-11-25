"""The database as the guards see it: run a statement, begin, commit, roll back.

The tool Lambda gives them an RDS Data API implementation (RdsData); the tests give them a fake. Aurora scales to zero,
so the first call after a pause can fail with DatabaseResumingException: wait and retry instead of failing the tool.
"""
import time


def val(cell):
    """The value of one Data API cell, or None."""
    return next(iter(cell.values())) if cell and "isNull" not in cell else None


class RdsData:
    def __init__(self, client, cluster_arn, secret_arn, database, tries=10, wait=5):
        self.c, self.cluster, self.secret, self.database = client, cluster_arn, secret_arn, database
        self.tries, self.wait = tries, wait

    def _resumed(self, fn):
        for attempt in range(self.tries):
            try:
                return fn()
            except self.c.exceptions.DatabaseResumingException:
                if attempt == self.tries - 1:
                    raise
                time.sleep(self.wait)

    @staticmethod
    def _param(name, value):
        if isinstance(value, int):
            return {"name": name, "value": {"longValue": value}}
        return {"name": name, "value": {"stringValue": str(value)}}

    def run(self, statement, params=None, tx=None):
        kw = dict(resourceArn=self.cluster, secretArn=self.secret, database=self.database, sql=statement,
                  parameters=[self._param(k, v) for k, v in (params or {}).items()])
        if tx:
            kw["transactionId"] = tx
        return self._resumed(lambda: self.c.execute_statement(**kw))

    def begin(self):
        return self._resumed(lambda: self.c.begin_transaction(
            resourceArn=self.cluster, secretArn=self.secret, database=self.database))["transactionId"]

    def commit(self, tx):
        self.c.commit_transaction(resourceArn=self.cluster, secretArn=self.secret, transactionId=tx)

    def rollback(self, tx):
        self.c.rollback_transaction(resourceArn=self.cluster, secretArn=self.secret, transactionId=tx)

    # exceptions that mean "the database refused this statement" (the Data API raises DatabaseErrorException)
    @property
    def refusals(self):
        return (self.c.exceptions.DatabaseErrorException, self.c.exceptions.BadRequestException)
