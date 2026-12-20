import setuptools

with open("requirements.txt", "r") as requirements:
    reqs = requirements.read().splitlines()

setuptools.setup(
    name='Auto-Umpire 2',
    version='1.7.1',
    description="Software to run the Cambridge Assassins' Guild",
    author="B. M. Syiek, P. Jackson, and A. C. Newton",
    author_email="",
    packages=setuptools.find_packages(include=['AU2*']),
    include_package_data=True,
    package_data={'AU2.frontends.gui': ['static/*']},
    install_requires=reqs,
    python_requires='>=3.11',
    entry_points={
        'console_scripts': [
            "au2 = AU2.__main__:safe_main",
            "au2_gui = AU2.frontends.gui.server:main",
            "au2_packager = AU2.frontends.au2_packager:main"
        ],
    },
)
