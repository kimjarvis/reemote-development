
class Tree:
    def execute(self):
        from reemote.operations.apt.packages import Packages
        r = yield Packages(packages=["tree"],present=True, sudo=True)